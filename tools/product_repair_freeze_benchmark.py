"""Pair equivalent freezing paths on one complete synthetic frozen payload."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import statistics
import time
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows import report_objects
from healthzip.workflows.period_report import _fast_json_compatible


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--before-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("healthzip.workflows._repair_original_freeze", args.before_source)
    before = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before)
    result = {"complete": False, "synthetic_only": True, "scope": "freeze_stage_only_not_full_report_or_P95",
        "before_source_sha256": hashlib.sha256(args.before_source.read_bytes()).hexdigest(),
        "after_source_sha256": hashlib.sha256(Path(report_objects.__file__).read_bytes()).hexdigest(),
        "os_cache": "retained", "concurrent_load": "shared host; independent correctness validation may overlap", "samples": []}
    args.output.parent.mkdir(exist_ok=True, parents=True)

    def save():
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")

    with closing(Repository(args.database)) as repo:
        assert repo.one("SELECT file_sha256 FROM import_batch")[0] == "synthetic-100000"
        row = repo.one("SELECT payload_json,markdown FROM joint_period_report ORDER BY created_at DESC LIMIT 1")
        original_row = tuple(row)
        payload = before.read_content(repo, json.loads(row[0]))
        result["payload_json_bytes"] = len(json.dumps(payload, ensure_ascii=False).encode())
        result["complete_training_rows"] = len(payload["multi_period"]["raw_training_records"])
        assert result["complete_training_rows"] == 10000
        result["legacy_gate"] = _fast_json_compatible(payload)
        for index in range(5):
            pair, manifests = {"index": index}, []
            # Alternate order to make transient shared load visible.
            for name, function in (("before", before.save_content), ("after", report_objects.save_content)) if index % 2 == 0 else (
                    ("after", report_objects.save_content), ("before", before.save_content)):
                start = time.perf_counter()
                manifest = function(repo, payload)
                pair[name + "_seconds"] = time.perf_counter() - start
                manifests.append(manifest)
            assert manifests[0] == manifests[1]
            restored = report_objects.read_content(repo, manifests[0])
            assert restored == payload
            pair["same_encoded_object_ids_and_manifest"] = True
            pair["same_complete_restored_payload"] = True
            pair["content_ref"] = manifests[0]["content_ref"]
            pair["reading_ref"] = manifests[0]["reading_ref"]
            assert (manifests[0]["content_decoder"] == "orjson-compatible-1") == result["legacy_gate"]
            result["samples"].append(pair)
            save()
            print(json.dumps(pair), flush=True)
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report ORDER BY created_at DESC LIMIT 1")) == original_row
    result.update(complete=True, old_frozen_report_bytes_unchanged=True,
        median_before_s=statistics.median(s["before_seconds"] for s in result["samples"]),
        median_after_s=statistics.median(s["after_seconds"] for s in result["samples"]))
    assert hashlib.sha256(Path(report_objects.__file__).read_bytes()).hexdigest() == result["after_source_sha256"]
    save()


if __name__ == "__main__":
    main()
