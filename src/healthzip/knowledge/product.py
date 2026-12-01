"""The product entry point keeps computation, retrieval and explanation separate."""
from __future__ import annotations

from healthzip.ai.client import explain_analysis

from .health_facts import comparison_cards, measurement_explanations, next_steps
from .metric_retrieval import claim_conflicts
from .store import dumps


def explain_metric(w, metric_id, analysis_task, metric_result, context=None, release_id=None, *,
                   mode='lexical', k=6, services=None, allow_explanation_network=False, ai_config=None,
                   query_form=None, candidate_scope='all'):
    evidence = w.retrieve_for_metric(metric_id, analysis_task, metric_result, context, release_id,
                                    mode=mode, k=k, services=services, query_form=query_form,
                                    candidate_scope=candidate_scope)
    observations = comparison_cards(metric_result)
    measurement = measurement_explanations(evidence)
    cards = []
    partial = not evidence['capability_permissions']['source_explanation']
    if evidence['matched_claims']:
        for claim in evidence['matched_claims']:
            if claim_conflicts(claim, evidence.get('conflicts', [])):
                continue
            cards.append({'id': 'claim:' + claim['claim_id'] + ':' + claim['claim_version'],
                'title': '可回答的来源部分' if partial else '来源一般解释',
                'status': 'reviewed_partial_source_explanation' if partial else 'reviewed_source_explanation',
                'summary': ('可回答的来源部分（完整证据仍不足）：' if partial else '来源一般解释：') + ' '.join(claim['statements'])
                    + ' 适用范围：' + dumps(claim['scope'])
                    + ''.join(' 依赖主张适用范围：' + dumps({'claim_id': dep['claim_id'], 'scope': dep['scope']})
                              for dep in claim.get('required_claims', [])),
                'facts': [], 'limitations': [*claim['limitations'],
                    '来源一般解释不证明个人效果，也不授予个人数值处方。'],
                'allowed_actions': ['查看原文与适用范围'],
                'source_feature_ids': claim['evidence_span_ids']})
    explanation = explain_analysis({'metrics': [metric_result], 'comparison_observations': observations, 'public_source_claims': cards},
        config=ai_config, allow_network=allow_explanation_network)
    if evidence['status'] == 'insufficient_evidence':
        explanation['limitations'] = list(dict.fromkeys([
            *explanation['limitations'], '完整知识证据不足；已核对的来源部分与确定性计算分别保留，未覆盖部分仍不可回答。']))
    return {'metric_id': metric_id, 'analysis_task': analysis_task,
            'evidence_context': evidence, 'explanation': explanation,
            'deterministic_observations': observations, 'measurement_explanations': measurement,
            'local_next_steps': next_steps(metric_result),
            'partial_source_explanations': cards if partial else []}
