"""Inventory Phase 5 validation inputs without changing historical evidence or local ledgers."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from healthzip.knowledge.rights import usage_rejection
from healthzip.knowledge.store import Libraries

ROOT = Path(__file__).resolve().parents[1]
PHASE0 = ROOT / "artifacts/v171_phase0/revision-20261206-02"
GOLD_DIRECTORY = ROOT / "artifacts/v15/retrieval"
FIXED_HOLDOUT = ROOT / "src/healthzip/knowledge/data/rag_holdout.json"
DEVELOPMENT_SET = FIXED_HOLDOUT.with_name("rag_eval_cases.json")
PUBLIC_CLAIMS = (
    "V15-CLAIM-MEASURED-ONE-RM-RELIABILITY-SCOPE", "MASTER-SLEEP-ORDER",
    "HC-CARTER-HRV-USE", "FOLLOWUP-SDNN-VALIDATION-TRANSFER",
)


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_by_material(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return {row["material_id"]: row for row in csv.DictReader(source)}


def gold_inventory():
    sets, case_ids = {}, {}
    for version in range(1, 5):
        gold = GOLD_DIRECTORY / f"benchmark-gold-{version}.json"
        receipt = read_json(gold.with_stem(f"{gold.stem}-freeze"))
        sha256 = digest(gold)
        assert receipt["gold_sha256"] == sha256, f"Freeze hash mismatch: {gold.name}"
        data = read_json(gold)
        case_ids[version] = {case["case_id"] for case in data["cases"]}
        assert len(case_ids[version]) == len(data["cases"]), f"Duplicate cases: {gold.name}"
        sets[f"gold_{version}"] = {"identity": data["dataset_identity"], "count": len(case_ids[version]),
            "sha256": sha256, "annotator": data["annotator"]}

    holdout = read_json(FIXED_HOLDOUT)
    dev = read_json(DEVELOPMENT_SET)
    fixed_hash = digest(FIXED_HOLDOUT)
    for filename in ("rag_holdout_core.json", "rag_holdout_core_research.json"):
        receipt = read_json(ROOT / "artifacts/v14/knowledge" / filename)
        assert (receipt["dataset_sha256"], receipt["case_count"]) == (fixed_hash, len(holdout["cases"]))
    holdout_sources = {source for case in holdout["cases"] for source in case["gold_source_ids"]}
    dev_sources = {source for case in dev["cases"] for source in case["gold_source_ids"]}
    return {"v15_history": sets, "gold_1_and_2_shared_case_ids": len(case_ids[1] & case_ids[2]),
        "v13_fixed_holdout": {"count": len(holdout["cases"]), "sha256": fixed_hash,
            "development_count": len(dev["cases"]),
            "shared_gold_source_ids": sorted(holdout_sources & dev_sources),
            "shared_case_ids": len({c["case_id"] for c in holdout["cases"]} & {c["case_id"] for c in dev["cases"]})},
        "phase5_independently_annotated_cases": 0, "state": "待独立标注", "new_scores": None}


def material_inventory():
    materials = read_json(PHASE0 / "material_inventory.json")["materials"]
    rights = csv_by_material(PHASE0 / "rights_matrix.csv")
    ids = [row["material_id"] for row in materials]
    assert ids == [f"M{i:02d}" for i in range(1, 13)] == list(rights)
    for key in ("doi", "sha256"):
        assert len({row[key].casefold() for row in materials}) == len(materials), key
    for row in materials:
        assert row["doi"] == rights[row["material_id"]]["doi"]
    return {"phase0_manifest_sha256": digest(PHASE0 / "material_inventory.json"),
        "original_works": ids[:-1], "additional_works": ids[-1:],
        "same_work_source_matches": read_json(PHASE0 / "phase0_completion.json")["materials"]["existing_same_work_matches"],
        "new_use_approvals": sum(row["new_production_use_approved"] != "no" for row in rights.values())}


@contextmanager
def immutable_connection(path):
    database = path.resolve()
    wal = database.with_name(database.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise ValueError(f"Use a consistent read-only snapshot for {database.name}; uncheckpointed WAL is present")
    before = database.stat()
    connection = sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only=ON")
        yield connection
    finally:
        connection.close()
    after = database.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (wal.exists() and wal.stat().st_size):
        raise ValueError(f"Authority snapshot changed during reading: {database.name}")


def governance(directory, training_db):
    with immutable_connection(directory / "sources.sqlite3") as sources, \
         immutable_connection(directory / "theories.sqlite3") as theories:
        # Reuse the normal source-identity and supersession checks without opening another connection.
        library = Libraries.__new__(Libraries)
        library.sources = sources
        counts = {table: sources.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                  for table in ("source", "version", "span", "source_review", "scientific_notice")}
        reviews = {table: [dict(row) for row in theories.execute(f"""SELECT status,
            json_extract(review_json,'$.reviewer_kind') AS reviewer_kind,
            json_extract(review_json,'$.independent_expert_validation') AS independent_expert_validation,
            count(*) AS versions FROM {table} GROUP BY 1,2,3 ORDER BY 1,2,3""")]
            for table in ("source_claim", "application_rule", "theory")}
        capabilities = [dict(row) for row in theories.execute("""SELECT status,
            json_extract(payload_json,'$.requested_capability') AS capability, count(*) AS versions
            FROM application_rule GROUP BY 1,2 ORDER BY 1,2""")]
        public_links = []
        for claim_id in PUBLIC_CLAIMS:
            for row in theories.execute("SELECT version,status,payload_json,review_json FROM source_claim WHERE claim_id=?",
                                        (claim_id,)):
                checked = json.loads(row["review_json"])
                for ref in json.loads(row["payload_json"])["evidence_links"]:
                    for span_id in ref["span_ids"]:
                        span = library.span(span_id, include_metadata=False)
                        if not span or (span["source_id"], span["version_id"]) != (ref["source_id"], ref["source_version_id"]):
                            raise ValueError(f"Broken source binding for {claim_id}")
                        rights = json.loads(span["rights_json"])
                        _, local_status = library.eligible(span, "fulltext")
                        public_links.append({"claim": claim_id, "claim_version": row["version"], "status": row["status"],
                            "review_date": checked.get("reviewed_at"), "reviewer_kind": checked.get("reviewer_kind"),
                            "source_version": span["version_id"], "span": span_id, "section_path": span["section_path"],
                            "license_id": rights.get("license_id"), "redistribution_allowed": rights.get("redistribution_allowed"),
                            "fulltext_status": local_status, "commercial_scope_rejection": usage_rejection(rights, "commercial")})

    mappings = None
    if training_db is not None:
        with immutable_connection(training_db) as ledger:
            mappings = [dict(row) for row in ledger.execute("""SELECT action,status,count(*) AS events
                FROM training_event WHERE entity_type=? GROUP BY 1,2 ORDER BY 1,2""", ("anatomy_mapping",))]
    return {"source_store_counts": counts, "review_counts": reviews, "rule_capability_counts": capabilities,
        "checked_public_claim_links": public_links, "anatomy_governance_events": mappings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knowledge-dir", type=Path)
    parser.add_argument("--training-db", type=Path, help="Optional anatomy governance aggregate only")
    args = parser.parse_args()
    if args.training_db is not None and args.knowledge_dir is None:
        parser.error("--training-db requires --knowledge-dir")
    evidence = {"generated_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "gold": gold_inventory(), "materials": material_inventory(),
        "governance": governance(args.knowledge_dir, args.training_db) if args.knowledge_dir else None}
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
