"""Fixed Gold-2 local lexical replay; no model calls or new independent labels.

This is a zero-model-budget A_filtered comparison, not a rerun of remote E.
Use an independent SQLite backup of the frozen corpus, preserving its release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from healthzip.knowledge import KnowledgeWorkbench, metric_retrieval
from healthzip.knowledge.retrieval_evaluation import aggregate, score_case
from healthzip.science import evaluate


def fraction(numerator, denominator, reason=None):
    return {'numerator': numerator, 'denominator': denominator,
            'value': numerator / denominator if denominator else None,
            'zero_denominator_reason': reason if not denominator else None}


def run(root, gold_path, output, release_id='v15-benchmark-corpus-2'):
    raw = gold_path.read_bytes()
    gold = json.loads(raw)
    if hashlib.sha256(raw).hexdigest() != '4c2f93fa5b2648bd42c4a5fae25c516a8ee69273a9c449aaddbc671c84ec0311':
        raise ValueError('original_gold_2_required')
    output.mkdir(parents=True, exist_ok=True)
    w = KnowledgeWorkbench(root)
    rows, details = [], []
    try:
        metric_retrieval._release(w, release_id)  # Preserve frozen membership.
        for case in gold['cases']:
            metric = evaluate(case['metric_id'], [], cutoff_time='2026-11-17T00:00:00+00:00',
                window_start='2026-11-01T00:00:00+00:00', window_end='2026-11-17T00:00:00+00:00')
            result = w.retrieve_for_metric(case['metric_id'], case.get('analysis_task', 'explain_metric'),
                metric, case['context'], release_id, mode='lexical', k=6, candidate_scope='all')
            scored = score_case(case, result, k=6)
            rows.append(scored)
            ranked = [s['span_id'] for s in result['evidence_spans'][:6]]
            required = {(c['claim_id'], c['claim_version']) for c in case.get('required_claims', [])}
            found = {(c['claim_id'], c['claim_version']) for c in result['matched_claims']}
            hit = set(ranked) & set(case['gold_span_ids'])
            abstained = result['status'] in {'insufficient_evidence', 'not_required_deterministic_computation'}
            details.append({'case_id': case['case_id'], 'status': result['status'],
                'expected_abstention': case['expected_abstention'], 'abstained': abstained,
                'recall_at_6': fraction(len(hit), len(set(case['gold_span_ids'])), 'zero_gold_policy_probe'),
                'precision_at_6': fraction(len(hit), len(ranked), 'no_returned_spans'),
                'required_subclaim_coverage': fraction(len(required & found), len(required), 'zero_required_claims'),
                'question_complete_support': not abstained and required <= found,
                'ranked_span_ids': ranked, 'missing_required_claims': sorted(required - found),
                'limitations': result['limitations'], 'conflicts': result['conflicts'],
                'applicability_exclusions': result['retrieval_audit'].get('excluded', []),
                'numeric_authority': result['capability_permissions'].get('numeric_candidate', False),
                'answer_semantic_correctness': 'not_scored_no_independent_answer_gold'})
            print(case['case_id'], result['status'], flush=True)
        answerable = [r for r in details if not r['expected_abstention']]
        unanswerable = [r for r in details if r['expected_abstention']]
        report = {'evaluation_purpose': 'exposed_fixed_gold_development_replay',
            'variant': 'A_filtered_lexical_zero_model_budget', 'gold_sha256': hashlib.sha256(raw).hexdigest(),
            'release_id': release_id, 'candidate_scope': 'all', 'k': 6, 'external_model_calls': 0,
            'new_independent_cases': 0, 'annotator': gold['annotator'], 'overall': aggregate(rows),
            'answerable_minimal_source_contract': fraction(sum(not r['abstained'] for r in answerable), len(answerable)),
            'unanswerable_correct_refusal': fraction(sum(r['abstained'] for r in unanswerable), len(unanswerable)),
            'question_complete_support': fraction(sum(r['question_complete_support'] for r in answerable), len(answerable)),
            'out_of_scope_numeric_authorizations': sum(bool(r['numeric_authority']) for r in details),
            'actual_answer_correctness': {'value': None, 'denominator': 0,
                'reason': 'No independent professional answer Gold; source contract is not answer correctness.'},
            'cases': details, 'software_scoring_rows': rows}
        (output / 'evaluation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        return report
    finally:
        w.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--gold', type=Path, default=Path('artifacts/v15/retrieval/benchmark-gold-2.json'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.root, args.gold, args.output)
