"""Local question receipt for the declared sleep/recorded-repetition comparison.

Consumes already retrieved, reviewed topic evidence. It neither searches private
records nor grants a new use to a source. Missing source support does not erase
the deterministic personal description. The receipt is safe to freeze alongside
the facts and preserves the same exact claims used by report source-status checks.
"""
from __future__ import annotations

from .store import digest, dumps
from .support import target_key, target_relations
from .topics import ANSWER_NEEDS

VERSION = 'sleep-strength-question-receipt-2'


def sleep_strength_receipt(comparison, evidence_by_question):
    """Record four distinct necessary checks and S0–S6 input/output references.

    ``comparison`` is the repository-computed sleep_strength object; optional
    fact IDs and summaries are copied, never generated or sent to a retriever.
    ``evidence_by_question`` accepts the existing report questions list or a
    mapping of W1/W6 to their ``question_sources`` result.
    """
    if isinstance(evidence_by_question, list):
        evidence_by_question = {q.get('question_id', q.get('id')): q.get('evidence', {})
                                for q in evidence_by_question}
    evidence_by_question = evidence_by_question or {}
    facts = comparison or {}
    fact_id = facts.get('fact_id') or digest(dumps(facts).encode())
    rows = (facts.get('value') or {}).get('groups', facts.get('comparisons', []))
    data_present = any(row.get('paired_session_count', len(row.get('rows', []))) > 0 for row in rows)
    required = [
        ('sleep_measurement', 'SLEEP-STRENGTH', 'recorded_sleep_measurement_scope', None),
        ('research_exposure', 'SLEEP-STRENGTH', 'acute_sleep_exposure_scope', None),
        ('target_outcome', 'SLEEP-STRENGTH', 'acute_sleep_task_outcome_scope', None),
        ('personal_pairing', 'W1', None, None),
    ]
    checks, refs, conflicts, failures = [], {}, [], []
    statement_relations, statement_targets, conflicting_refs = {}, {}, set()
    for check_id, question_id, need, purpose in required:
        evidence = evidence_by_question.get(question_id, {}) or {}
        if 'evidence' in evidence:
            evidence = evidence['evidence'] or {}
        context = evidence.get('applicability_context', {})
        items = evidence.get('items', [])
        relations, complete_relations, target = [], set(), None
        if check_id == 'personal_pairing':
            status = 'described' if data_present else 'no_comparable_records'
            selected = []
            reason = 'deterministic_personal_description_only' if data_present else 'no_paired_personal_facts'
        else:
            target = target_key(ANSWER_NEEDS[need]['target_claim']) if need else None
            answer = evidence.get('retrieval', {}).get('answer_status', {}).get(need, {})
            selected = [item for item in items if item.get('citations')
                        and item.get('recommendation_allowed') is not False
                        and target_relations(target, item.get('answer_bindings', []), context, require_complete=False)]
            relations = sorted({relation for item in selected
                for relation in target_relations(target, item.get('answer_bindings', []), context, require_complete=False)})
            complete_relations = {relation for item in selected
                for relation in target_relations(target, item.get('answer_bindings', []), context)}
            blocked = [item for item in evidence.get('restricted_items', [])
                if target_relations(target, item.get('answer_bindings', []), context)]
            if answer.get('direction_conflict'):
                relations = sorted(set(relations) | set(answer.get('available_relations', [])))
            opposed = {'supports', 'refutes'} <= set(relations) or answer.get('direction_conflict') is True
            if blocked or opposed:
                selected = [*selected, *blocked]
                status, reason = 'conflicting_evidence', 'required_subclaim_conflicted'
                if opposed:
                    conflicts.append({'target_claim': ANSWER_NEEDS[need]['target_claim'],
                        'relations': relations, 'complete_relations': sorted(complete_relations),
                       'partial_relations': sorted(set(relations) - complete_relations), 'reason': 'opposite_relations_same_scoped_proposition',
                        'claim_refs': [{'claim_id': i['claim_id'], 'version': i['version']}
                            for i in (answer.get('relation_refs', []) if answer.get('direction_conflict') else selected)]})
                conflicting_refs.update((i['claim_id'], i['version']) for i in selected)
            elif selected and not complete_relations:
                status, reason = 'qualified_partial_source_context', 'required_subclaim_partially_covered'
            elif selected:
                status = ('refuted_source_context' if 'refutes' in complete_relations else
                          'supported_source_context' if 'supports' in complete_relations else 'qualified_source_context')
                reason = None
            elif evidence.get('status') in {'source_unavailable', 'service_error', 'service_failure', 'unavailable'}:
                status, reason = 'service_failure', evidence.get('reason', 'knowledge_service_unavailable')
            elif evidence.get('status') in {'not_configured', 'not_requested'}:
                status, reason = 'source_unavailable', evidence.get('reason', evidence['status'])
            else:
                answer = evidence.get('retrieval', {}).get('answer_status', {}).get(need, {})
                exclusions = answer.get('excluded', [])
                rights = [x for x in exclusions if any(word in x.get('reason', '')
                          for word in ('rights', 'usage', 'license', 'noncommercial'))]
                status, reason = ('no_usage_rights', rights[0]['reason']) if rights else (
                    'no_applicable_claim', exclusions[0]['reason'] if exclusions else
                    answer.get('status') or 'no_current_applicable_reviewed_subclaim')
            conflicts.extend(evidence.get('conflicts', []))
        selected_refs = []
        if check_id != 'personal_pairing' and answer.get('direction_conflict'):
            for ref in answer.get('relation_refs', []):
                key = ref['claim_id'], ref['version']
                refs[key] = {**ref, 'question_id': question_id}
                conflicting_refs.add(key)
                selected_refs.append({'claim_id': key[0], 'version': key[1]})
            relations = sorted(set(relations) | set(answer.get('available_relations', [])))
        for item in selected:
            key = (item['claim_id'], item['version'])
            ref = {'claim_id': key[0], 'version': key[1], 'question_id': question_id,
                   'reviewer_kind': item.get('reviewer_kind'),
                   'answer_bindings': item.get('answer_bindings', []),
                   'review_status': 'reviewed_current_at_retrieval',
                   'source_use_status': 'permitted_at_retrieval',
                   'citations': item['citations'], 'scope': item.get('scope', {}),
                   'limitations': item.get('limitations', [])}
            refs[key] = ref
            item_relations = target_relations(target, item.get('answer_bindings', []), context, require_complete=False)
            statement_relations.setdefault(key, set()).update(item_relations)
            if need:
                statement_targets.setdefault(key, []).append({'check': check_id,
                    'target_claim': ANSWER_NEEDS[need]['target_claim'], 'relations': item_relations,
                    'complete_relations': target_relations(target, item.get('answer_bindings', []), context),
                    'scope': item.get('scope', {}), 'applicability_context': context})
            selected_refs.append({'claim_id': key[0], 'version': key[1]})
        checks.append({'check': check_id, 'status': status, 'reason': reason,
                       'target_claim': ANSWER_NEEDS[need]['target_claim'] if need else None,
                       'relations': relations, 'complete_relations': sorted(complete_relations),
                       'partial_relations': sorted(set(relations) - complete_relations),
                       'fact_refs': [fact_id] if check_id == 'personal_pairing' else [],
                       'claim_refs': list({(r['claim_id'], r['version']): r for r in selected_refs}.values()), 'question_ref': question_id})
        if reason and check_id != 'personal_pairing':
            failures.append({'check': check_id, 'reason': reason})
    supported = [c for c in checks if c['status'] in {
        'supported_source_context', 'refuted_source_context', 'qualified_source_context'}]
    partial_context = any(c['status'] == 'qualified_partial_source_context' for c in checks)
    source_status = ('complete_source_context' if len(supported) == 3 else
                     'partial_source_context' if supported or partial_context else
                     'conflicting_evidence' if any(c['status'] == 'conflicting_evidence' for c in checks) else
                     'service_failure' if any(c['status'] == 'service_failure' for c in checks) else
                     'no_usage_rights' if any(c['status'] == 'no_usage_rights' for c in checks) else
                     'source_unavailable' if any(c['status'] == 'source_unavailable' for c in checks) else
                     'no_applicable_claim')
    status = ('partial_answer' if data_present and source_status != 'complete_source_context' else
              'descriptive_answer' if data_present else 'no_comparable_records')
    query_evidence = evidence_by_question.get('SLEEP-STRENGTH', {}) or {}
    if 'evidence' in query_evidence:
        query_evidence = query_evidence['evidence'] or {}
    query_status = query_evidence.get('status', 'not_requested')
    query_audit = query_evidence.get('retrieval') or {}
    query_refs = []
    for label, audit in [('initial', query_audit), ('supplemental', query_audit.get('supplemental_pass') or {})]:
        if audit.get('audit_id'):
            query_refs.append({'question_id': 'SLEEP-STRENGTH', 'pass': label,
                               'audit_id': audit['audit_id'], 'mode': audit.get('requested_mode'),
                               'k': audit.get('requested_k')})
    if query_status in {'service_failure', 'service_error'}:
        query_state, query_reason = 'failed', query_evidence.get('reason', query_status)
    elif query_status in {'not_configured', 'source_unavailable', 'unavailable'}:
        query_state, query_reason = 'unavailable', query_evidence.get('reason', query_status)
    elif query_audit:
        query_state, query_reason = 'executed', None
    else:
        query_state, query_reason = 'not_requested', query_evidence.get('reason', query_status)
    stages = [
        {'stage': 'S0', 'state': 'executed', 'inputs': ['declared_sleep_to_recorded_repetitions'], 'outputs': [fact_id]},
        {'stage': 'S1', 'state': 'executed', 'inputs': [fact_id], 'outputs': ['personal_pairing'],
         'reason': None if data_present else 'no_paired_personal_facts'},
        {'stage': 'S2', 'state': 'executed', 'inputs': [fact_id], 'outputs': [fact_id],
         'authority': 'descriptive_only'},
        {'stage': 'S3', 'state': 'executed', 'inputs': [fact_id], 'outputs': [c[0] for c in required]},
        {'stage': 'S4', 'state': query_state, 'retrieval_status': query_status, 'query_refs': query_refs,
         'inputs': ['W1', 'SLEEP-STRENGTH'], 'outputs': [r['claim_id'] + '@' + r['version'] for r in refs.values()],
         'reason': query_reason, 'additional_queries': 0},
        {'stage': 'S5', 'state': 'executed', 'inputs': [c[0] for c in required], 'outputs': [source_status],
         'failures': failures, 'conflicts': list({dumps(c): c for c in conflicts}.values())},
        {'stage': 'S6', 'state': 'executed', 'inputs': [fact_id, source_status], 'outputs': [status],
         'generation': 'deterministic', 'external_model_calls': 0},
    ]
    direction_notes = [f"针对命题‘{c['target_claim']['proposition']}’，同一适用范围内存在支持与反驳；不能宣布单向成立。双方来源与定位保留在依据中，原文按本次展示范围读取。"
        for c in checks if c['status'] == 'conflicting_evidence' and {'supports', 'refutes'} <= set(c['relations'])]
    statements = []
    for question_id in ('W1', 'SLEEP-STRENGTH'):
        evidence = evidence_by_question.get(question_id, {}) or {}
        if 'evidence' in evidence:
            evidence = evidence['evidence'] or {}
        for item in [*evidence.get('items', []), *evidence.get('restricted_items', [])]:
            if (item.get('claim_id'), item.get('version')) in refs and item.get('statement'):
                key = (item['claim_id'], item['version'])
                directions = sorted(statement_relations.get(key, set()))
                judgments = statement_targets.get(key, [])
                full_directions = {r for j in judgments for r in j.get('complete_relations', [])}
                label = '、'.join(({'supports': '来源支持', 'refutes': '来源反驳', 'qualifies': '来源限定'}[r]
                    if r in full_directions or r == 'qualifies' else
                    {'supports': '来源部分支持', 'refutes': '来源部分反驳'}[r]) for r in directions)
                if key in conflicting_refs:
                    label = '同一命题存在相反证据；' + label
                judgments = statement_targets.get(key, [])
                target_text = ('；对应命题：' + '；'.join(dict.fromkeys(
                    j['target_claim']['proposition'] for j in judgments))
                    if any(r in directions for r in ('refutes', 'qualifies')) else '')
                statements.append({'statement': label + target_text + '：' + item['statement'],
                                   'target_judgments': judgments,
                                   'source_statement': item['statement'], 'relations': directions,
                                   'claim_id': item['claim_id'],
                                   'version': item['version'], 'citations': item['citations'],
                                   'limitations': item.get('limitations', [])})
    return {'version': VERSION, 'fact_id': fact_id, 'status': status, 'source_status': source_status,
            'checks': checks, 'stages': stages, 'source_claim_refs': list(refs.values()),
            'statements': list({(s['claim_id'], s['version']): s for s in statements}.values()),
            'direction_notes': direction_notes,
            'allowed_use': 'personal_description_and_reviewed_source_context',
            'personal_cause_allowed': False, 'numeric_training_decision_allowed': False,
            'independent_professional_review': 'pending',
            'limitations': ['相对个人历史较短不等同于研究中的睡眠干预。',
                            '群体急性研究不能确证个人多周次数变化的原因。']}
