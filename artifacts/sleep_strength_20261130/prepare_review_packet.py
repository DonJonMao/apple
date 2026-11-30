"""Prepare unsigned review materials; exposed cases add no independent N."""
import argparse
import hashlib
import json
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[2]


def main(output):
    output.mkdir(parents=True, exist_ok=False)
    artifacts = ROOT / "artifacts/sleep_strength_20261130"
    gold_bytes = (ROOT / "artifacts/v15/retrieval/benchmark-gold-2.json").read_bytes()
    gold = json.loads(gold_bytes)
    replay = json.loads((artifacts / "knowledge/lexical-after/evaluation.json").read_text())
    results = {r["case_id"]: r for r in replay["cases"]}
    cases, key = [], []
    for case in gold["cases"]:
        identity = hashlib.sha256(case["case_id"].encode()).hexdigest()[:12]
        answer = results[case["case_id"]]
        cases.append({"review_id": identity, "metric_id": case["metric_id"],
            "analysis_task": case["analysis_task"], "context": case["context"],
            "submitted_retrieval_status": answer["status"],
            "submitted_ranked_span_ids": answer["ranked_span_ids"],
            "submitted_limitations": answer["limitations"],
            "submitted_conflicts": answer["conflicts"],
            "independent_answer_semantics": "not_previously_scored"})
        key.append({"review_id": identity, "original_case_id": case["case_id"],
            "original_ai_annotations": case})
    reports = json.loads((artifacts / "reports-final/receipt.json").read_text())["reports"]
    for report in [r for r in reports if r["period"] == "month"]:
        group = report["comparison"][0]
        identity = hashlib.sha256(report["scenario"].encode()).hexdigest()[:12]
        cases.append({"review_id": identity, "question": "这些训练前睡眠与同条件原工作组次数能说明什么？",
            "synthetic_records": [{k: row[k] for k in ("date", "sleep_minutes", "reps", "rir",
                "sleep_start", "sleep_end", "sleep_available_at", "training_started_at")}
                for row in group["rows"]],
            "physical_condition": {k: group[k] for k in ("title", "load", "load_unit", "load_basis", "position")},
            "submitted_description": group["summary"],
            "submitted_source_receipt": report["knowledge_receipt"]["sleep_strength"]})
        key.append({"review_id": identity, "software_hand_calculation": report["manual"],
            "professional_gold": None})
    Random(11302026).shuffle(cases)
    source = json.loads((artifacts / "knowledge/final/source-context.json").read_text())
    packet = {"status": "awaiting_independent_review", "new_independent_cases": 0,
        "scope": "Known development cases; evaluator materials omit stored expected labels. No new independent validity claim.",
        "original_gold_sha256": hashlib.sha256(gold_bytes).hexdigest(),
        "instructions": ["Do not consult the separate software key while reviewing.",
            "Use current permitted originals and repository scoring rules; assess source identity, exact location, population, exposure, outcome, conflicts and licensed use separately.",
            "Assess personal numbers, units, dates, denominators, timing, counterexamples and any causal or prescriptive overreach against the synthetic inputs.",
            "Record correct substantive answers, partial answers, over-refusals and false permissions separately. A minimal source contract is not answer correctness.",
            "Return identity, professional role, independence/conflicts and signed findings; no agent has signed this form."],
        "scoring_implementation": "src/healthzip/knowledge/retrieval_evaluation.py",
        "original_scoring_protocol": "docs/v15_development_replay_1_5_1.md",
        "new_source_originals_awaiting_review": source["readings"],
        "cases": cases}
    form = {"reviewer_name": None, "professional_role": None, "independence_statement": None,
        "reviewed_at": None, "signature": None,
        "cases": [{"review_id": c["review_id"], "fact_correctness": None,
            "source_location": None, "applicability": None, "subclaim_coverage": None,
            "conflict_identification": None, "answer_status": None, "overreach": None,
            "rationale_and_original_refs": None} for c in cases]}
    for name, data in (("reviewer-material.json", packet), ("unsigned-review-form.json", form),
                       ("separate-ai-and-software-key.json", {"professional_gold": None, "cases": key})):
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(output), "review_cases": len(cases), "signed": False,
        "new_independent_cases": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
