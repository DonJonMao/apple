"""Replay unchanged numeric advice around unrelated synthetic oxygen imports.

Runs with both the baseline and changed source trees. Full group equality is
checked within each database; a declared semantic projection is used across
separately created fixtures whose actual UUIDs and creation times differ.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import runpy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pytest import MonkeyPatch

from healthzip.importers.incremental import import_json_payload
from healthzip.training.current import current_advice


def _without_source_ids(value):
    if isinstance(value, dict):
        return {key: _without_source_ids(item) for key, item in value.items() if key != "source_set_id"}
    if isinstance(value, list):
        return [_without_source_ids(item) for item in value]
    return value


def semantic_groups(advice, service):
    output = []
    for group in advice["groups"]:
        row = service.get_set(group["set_uuid"])
        options = []
        for option in group["options"]:
            metric = option["metric"]
            applicability = metric.get("candidate_applicability", {})
            basis = option.get("basis", {})
            options.append({**{key: option.get(key) for key in ("strategy", "load", "load_unit", "reps", "rir", "limitations", "excluded_rules")},
                "metric": {**{key: metric.get(key) for key in ("business_rule_id", "algorithm_version", "data_status", "reason_codes")},
                    "value": _without_source_ids(metric.get("value")),
                    "candidate_applicability": {**{key: applicability.get(key) for key in ("applicable", "status", "reason_codes")},
                        "checks": [{key: check.get(key) for key in ("group", "applicable", "reason_codes", "observations")}
                            for check in applicability.get("checks", [])]}},
                "actionable": option.get("load") is not None and applicability.get("applicable") is True,
                "basis": {**{key: basis.get(key) for key in ("weight_origin", "repetitions_origin", "rir_origin", "plan", "available_loads", "scope")},
                    "rules": [{key: rule.get(key) for key in ("theory_id", "version", "review_status", "reviewer", "capability",
                        "evidence_spans", "rights_verified", "scope_matches", "applicability", "permitted_actions", "limits")}
                        for rule in basis.get("rules", [])]}})
        output.append({"original_position": row.get("set_number"), "target_revision": group["original_target"]["revision"],
            "completion_state": group["original_target"]["completion_state"],
            "target": group["original_target"]["target"], "options": options})
    return output


def run(output, *, label):
    source_root = Path(__file__).resolve().parents[1]
    inspected_files = ("tools/sleep_strength_oxygen_acceptance.py", "src/healthzip/training/current.py",
        "src/healthzip/training/daily_decisions.py", "tests/integration/test_current_training_flow.py")
    hashes_before = {name: hashlib.sha256((source_root / name).read_bytes()).hexdigest() for name in inspected_files}
    output.mkdir(parents=True, exist_ok=True)
    path = output / "isolated-fixture"
    path.mkdir(exist_ok=False)
    fixture = runpy.run_path("tests/integration/test_current_training_flow.py")["fixture"]
    with MonkeyPatch.context() as monkeypatch:
        repo, service, instance, _, _ = fixture(path, monkeypatch)
        before = current_advice(repo, instance["id"])
        count_before = repo.one("SELECT count(*) AS n FROM current_training_advice")["n"]
        end = datetime.now(timezone.utc) - timedelta(minutes=2)
        samples = [{"id": f"synthetic-unrelated-oxygen-{index}", "type": "HKQuantityTypeIdentifierOxygenSaturation",
            "value": 97 + index % 2, "unit": "%", "start": (end - timedelta(seconds=index * 5)).isoformat(),
            "end": (end - timedelta(seconds=index * 5)).isoformat(), "sourceName": "Synthetic unrelated oxygen watch",
            "device": "synthetic-oxygen-device", "sourceVersion": "synthetic-v1", "protocol_id": "synthetic-oxygen-v1"}
            for index in range(40)]
        imported = import_json_payload({"samples": samples}, repo, source_name="synthetic-oxygen-exporter", source_kind="canonical")
        assert imported.status == "completed" and imported.new == 40
        after = current_advice(repo, instance["id"])
        assert before["groups"] == after["groups"], "Unrelated oxygen changed existing decision groups"
        assert before["advice_id"] == after["advice_id"], "Unrelated oxygen caused a new issued suggestion"
        assert repo.one("SELECT count(*) AS n FROM current_training_advice")["n"] == count_before
        projection = semantic_groups(before, service)
        assert projection == semantic_groups(after, service)
        heavier = next(o for g in projection for o in g["options"] if o["strategy"] == "heavier_lower_reps")
        assert (heavier["load"], heavier["reps"], heavier["rir"], heavier["actionable"]) == (34, 8, 2, True)
        hashes = {name: hashlib.sha256((source_root / name).read_bytes()).hexdigest() for name in inspected_files}
        assert hashes == hashes_before, "Source files changed during acceptance"
        receipt = {"label": label, "data_kind": "synthetic_only", "external_model_calls": 0,
            "import": imported.as_dict(), "full_groups_equal": before["groups"] == after["groups"],
            "issued_identity_equal": before["advice_id"] == after["advice_id"],
            "issued_count_before": count_before, "issued_count_after": count_before,
            "projection_contract": "all_options_load_reps_rir_original_position_actionability_reasons_rule_versions_targets_limits",
            "semantic_groups": projection, "source_hashes": hashes, "source_hashes_before": hashes_before,
            "source_unchanged_during_run": hashes == hashes_before,
            "authority_scope": "SYNTHETIC reviewer identity from existing fixture; no production scientific approval",
            "comparison_scope": "within_database_full_groups_equal; cross_source_compare_semantic_groups_actual_fixture_UUID_and_creation_times_differ"}
        (output / "before-groups.json").write_text(json.dumps(before["groups"], ensure_ascii=False, indent=2) + "\n")
        (output / "after-groups.json").write_text(json.dumps(after["groups"], ensure_ascii=False, indent=2) + "\n")
        (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        repo.close()
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    receipt = run(args.output.resolve(), label=args.label)
    print(json.dumps({key: receipt[key] for key in ("label", "full_groups_equal", "issued_identity_equal", "issued_count_before", "issued_count_after")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
