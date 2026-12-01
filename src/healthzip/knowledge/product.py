"""The product entry point keeps computation, retrieval and explanation separate."""
from __future__ import annotations

from healthzip.ai.client import explain_analysis

from .health_facts import comparison_cards, measurement_explanations, next_steps
from .metric_retrieval import claim_conflicts
from .store import dumps


def evidence_requirement_messages(evidence):
    """Human guidance derived only from typed evidence/permission requirements."""
    gaps = evidence.get('evidence_gaps', [])
    grouped = {}
    labels = {'population': '人群', 'measurement_protocol': '测量方法与协议',
              'srpe_scale': '整场感知强度量表', 'srpe_collection': '整场评分采集时点'}
    for gap in gaps:
        kind, field, evidence_type = gap['kind'], gap.get('field'), gap.get('evidence_type')
        if kind == 'usage_rights':
            category = 'usage_rights'
            message = '当前用途受来源使用许可限制；应核对此用途的许可或选择获准来源，增加训练记录不能解除许可限制。'
        elif kind == 'applicability_mismatch':
            category = 'applicability_review'
            message = '当前' + labels.get(field, '适用范围') + '缺少适用的已审核方法依据；应补相应方法与适用范围审核，增加训练记录不能改变研究适用范围。'
        elif kind == 'missing_context':
            category = 'applicability_context'
            message = '尚未确认所需的' + labels.get(field, '适用信息') + '；请核对已记录的实际条件，不能改写个人条件来套用来源。'
        elif kind == 'missing_evidence_type' and evidence_type == 'measurement_definition':
            category = 'definition_review'
            message = '尚缺这项指标具体测量定义的适用审核依据；应补相应定义与测量方法审核，增加训练记录不能补足这类依据。'
        elif kind == 'missing_evidence_type' and evidence_type in {'method_assumptions', 'measurement_protocol', 'measurement_uncertainty'}:
            category = 'method_review'
            message = '尚缺适用于该问题的已审核方法依据；需要核对方法前提、测量协议或测量不确定性，增加训练记录不能代替方法审核。'
        elif kind == 'reviewed_source_state':
            category = 'source_review'
            message = '相关来源或用途审核已失效或待复核；请核对当前有效版本与审核，已有个人记录不填补此缺项。'
        elif kind == 'conflicting_evidence':
            category = 'conflicting_evidence'
            message = '相关依据仍存在分歧；需核对同一命题和适用范围，不能用增加训练记录消除文献分歧。'
        elif kind == 'access_scope':
            category = 'access_scope'
            message = '当前查询范围不允许读取这些记录；补充个人训练记录不能改变访问权限。'
        elif kind == 'missing_evidence_type':
            category = 'reviewed_evidence'
            message = '现有资料尚未覆盖该指标所需的全部用途审核；请补充与此用途匹配的依据，合法可答部分仍保留。'
        else:
            continue
        entry = grouped.setdefault(category, {'kind': category, 'message': message, 'basis': []})
        entry['basis'].append(gap)
    return list(grouped.values())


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
    guidance = evidence_requirement_messages(evidence)
    if metric_result.get('data_status') in {'insufficient', 'not_imported'}:
        guidance.append({'kind': 'personal_records',
            'message': ('个人记录也不足；记录缺项与上述资料审核、适用范围或许可缺项相互独立。' if guidance else
                        '个人记录不足；可补充这项指标所需的实际记录后再比较。'),
            'basis': [{'data_status': metric_result['data_status'], 'reason_codes': metric_result.get('reason_codes', []),
                       'valid_n': metric_result.get('valid_n')}]})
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
    if guidance:
        messages = [g['message'] for g in guidance]
        explanation['limitations'] = list(dict.fromkeys([*explanation.get('limitations', []), *messages]))
        if explanation.get('source') != 'ai':
            # A generic empty-card fallback cannot tell a user to collect more
            # records when the missing input is research scope or reuse rights.
            canonical_usable = metric_result.get('data_status') not in {'insufficient', 'not_imported'}
            previous = explanation.get('summary', '') if canonical_usable or observations or cards else ''
            explanation['summary'] = '；'.join([*([previous] if previous else []), *messages])
    if evidence['status'] == 'insufficient_evidence':
        explanation['limitations'] = list(dict.fromkeys([
            *explanation.get('limitations', []), '完整知识证据不足；已核对的来源部分与确定性计算分别保留，未覆盖部分仍不可回答。']))
    return {'metric_id': metric_id, 'analysis_task': analysis_task,
            'evidence_context': evidence, 'explanation': explanation,
            'deterministic_observations': observations, 'measurement_explanations': measurement,
            'local_next_steps': next_steps(metric_result),
            'partial_source_explanations': cards if partial else [],
            'evidence_guidance': guidance}
