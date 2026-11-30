"""Append the retained Craven exposure/task limits to an isolated public library.

No personal database, model service or network is opened. Original bytes must
match the checked CC-BY version. The only new authority is AI-assisted source
context; independent scientific review and all training decisions remain pending.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from healthzip.knowledge import KnowledgeWorkbench, domains, vector_index
from healthzip.knowledge.core import _spans
from healthzip.knowledge.topics import ANSWER_NEEDS, question_sources

VERSION = 'sleep-strength-source-context-2026-11-30.1'
SOURCE_VERSION = 'R4:fulltext:89f5d4c3f1608f83a09b:jats-owned-text-1.4.1'
HASHES = {
    2: 'd54932f09e43d01e006463f686d6fc5bb6250a612908b3ff1c60330d76545730',
    22: 'dba1c86c31e0efe9a213c91475602b841f8d7b5c59a161f0d2caef01a55b3808',
    55: 'aebbdd32ee9f19877dcf7f88f3feed21aca62a52d4b2af4433f07fbba772a86b',
    56: 'ef8cbd582efbe1c5120fc21925d22482851a43c6d65f69442763ef1bae155829',
}
CLAIM = 'SLEEP-STRENGTH-CRAVEN-TRANSFER-LIMITS'
REVIEW = {'reviewer': 'Codex retained-original passage review, 2026-11-30',
          'reviewer_kind': 'ai_assisted', 'reviewed_at': '2026-11-30',
          'content_checked': True, 'application_checked': True,
          'independent_expert_validation': False,
          'rationale': 'Read complete retained abstract inclusion, Table 1, strength paragraph 43 and Table 5. Limited exposure/task transfer explanation only; no new prescription or personal effect.'}


def apply(w):
    from healthzip.knowledge.core import _claim
    measurement_id = 'FOLLOWUP-SLEEP-EPISODE-COMPARABILITY'
    measurement_version = 'followup-2026-11-27.1'
    original, _, _ = _claim(w, {'claim_id': measurement_id, 'version': measurement_version})
    if original.get('conditions'):
        raise ValueError('existing_sleep_measurement_claim_has_unchecked_conditions')
    span_ids = [f'{SOURCE_VERSION}:s{n:05d}' for n in HASHES]
    refs = [{'source_id': 'R4', 'source_version_id': SOURCE_VERSION, 'span_ids': span_ids}]
    _spans(w, refs)  # Existing current lifecycle, exact identity and rights checks.
    for n, expected in HASHES.items():
        if w.lib.span(f'{SOURCE_VERSION}:s{n:05d}', include_metadata=False)['text_hash'] != expected:
            raise ValueError('retained_original_hash_mismatch')
    unit = w.lib.sources.execute('SELECT domains_json,assignment_status FROM retrieval_unit WHERE span_id=?',
                                (span_ids[0],)).fetchone()
    vector_index.register_spans(w, SOURCE_VERSION, json.loads(unit[0]) if unit else ['recovery'],
                                assignment_status=unit[1] if unit else 'provisional')
    for sid in span_ids:
        if not w.lib.sources.execute('SELECT 1 FROM retrieval_unit_domain_review WHERE span_id=?', (sid,)).fetchone():
            vector_index.review_unit_domains(w, [sid], ['recovery'], REVIEW)
    w.review_claim({'claim_id': CLAIM, 'version': VERSION, 'conditions': [],
        'statement': 'Craven等的综述研究急性睡眠丢失后的表现，使用明确的睡眠干预和对照口径。其任务分类将单次最大力量与多次力量耐力分开，上肢力量亚组也未重复总体力量分析的明确下降结果。本人某夜主睡眠比历史短，不自动等同实验性睡眠限制；总体效应不能解释个人三周的卧推工作组次数。',
        'limitations': ['急性、群体实验结果不验证个人多周关联或病因，也不提供训练加减量。',
                        '上肢力量区间跨零不证明睡眠对上肢或每个人完全无影响。',
                        '工作组实际次数与单次最大力量结局不同；RIR及训练条件仍须保留。',
                        '设备主睡眠、当地日总量与向前24小时时长不可互换。'],
        'scope': {'explanation_purpose': 'measurement_context',
                  'study_design': 'systematic review and meta-analysis of controlled acute sleep loss',
                  'exposure': 'sleep loss <=6 h in any 24 h; control >6 h; not a product classification threshold',
                  'comparison': 'within-study intervention/control; not personal historical typical range',
                  'outcome': 'single maximal force (strength) separate from >=2 repetitions (strength-endurance)',
                  'population': 'included study participants; not validated for this individual',
                  'time_scale': 'acute sleep loss before subsequent exercise; not multiweek adaptation',
                  'reported_effect': {'upper_body_strength': {'mean_percent': -1.63,
                      'ci95_percent': [-3.30, 0.04], 'outcome_measures': 18, 'table': 'Table 5'},
                      'personal_repetition_effect': 'not_reported_and_not_applicable'},
                  'use': 'acute_sleep_exposure_and_task_transfer_limits_only'},
        'evidence_links': refs}, REVIEW)
    bindings = []
    for need_id in ('acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope'):
        need = ANSWER_NEEDS[need_id]
        bindings.append({key: need[key] for key in ('question', 'target_claim')} | {
            'relation': 'supports', 'answer_complete': True, 'target_coverage_complete': True,
            'rationale': 'Exact retained inclusion, task definitions and upper-limb subgroup support only these transfer limits.'})
    edge = domains.link(w, origin={'type': 'claim', 'id': CLAIM, 'version': VERSION},
        relation='limits', target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=span_ids, applicability={}, actor=REVIEW['reviewer'],
        rationale='Question-specific acute exposure and task boundaries, not personal causal authority.',
        evidence_types=['measurement', 'comparison', 'mechanism_or_exception'],
        review=REVIEW, answer_bindings=bindings)
    # Reuse the exact existing measurement claim/review; a new question binding
    # does not re-review a device or modify the original claim authority.
    measurement_spans = [sid for ref in original['evidence_links'] for sid in ref['span_ids']]
    need = ANSWER_NEEDS['recorded_sleep_measurement_scope']
    measurement_edge = domains.link(w,
        origin={'type': 'claim', 'id': measurement_id, 'version': measurement_version}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=measurement_spans, applicability={}, actor=REVIEW['reviewer'],
        rationale='Reuse the existing reviewed sleep measurement limits for the exact question.',
        evidence_types=need['purposes'], review=REVIEW,
        answer_bindings=[{key: need[key] for key in ('question', 'target_claim')} | {
            'relation': 'supports', 'answer_complete': True, 'target_coverage_complete': True,
            'rationale': 'Existing checked sleep episode and coverage claim directly answers this measurement question.'}])
    return {'claim_id': CLAIM, 'version': VERSION, 'edge': edge, 'span_ids': span_ids,
            'existing_measurement_claim': measurement_id, 'measurement_edge': measurement_edge}


def run(root, output, *, install=False):
    output.mkdir(parents=True, exist_ok=True)
    w = KnowledgeWorkbench(root)
    try:
        legacy_before = question_sources(w, 'W6')
        before = question_sources(w, 'SLEEP-STRENGTH')
        applied = apply(w) if install else None
        after = question_sources(w, 'SLEEP-STRENGTH')
        legacy_after = question_sources(w, 'W6')
        def semantic(answer):
            return {'items': answer['items'], 'restricted_items': answer['restricted_items'],
                    'conflicts': answer['conflicts'], 'answer_status': answer['retrieval']['answer_status']}
        reading = []
        for n in HASHES:
            span = w.lib.span(f'{SOURCE_VERSION}:s{n:05d}', include_metadata=False)
            reading.append({key: span[key] for key in ('span_id', 'section_path', 'text_hash')}
                           | {'locator': json.loads(span['locator_json']),
                              'eligible': w.lib.eligible(span, 'fulltext')})
        result = {'version': VERSION, 'source_id': 'R4', 'source_version': SOURCE_VERSION,
                  'url': 'https://doi.org/10.1007/s40279-022-01706-y',
                  'license': 'CC-BY', 'review': REVIEW, 'readings': reading,
                  'before': before, 'applied': applied, 'after': after,
                  'existing_w6_before': semantic(legacy_before), 'existing_w6_after': semantic(legacy_after),
                  'existing_w6_exact_semantics_preserved': semantic(legacy_before) == semantic(legacy_after),
                  'external_model_calls': 0, 'private_health_opened': False,
                  'independent_professional_review': 'pending'}
        (output / 'source-context.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        return result
    finally:
        w.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    result = run(args.root, args.output, install=args.apply)
    print(json.dumps({'before': result['before']['retrieval']['answer_status'],
                      'after': result['after']['retrieval']['answer_status']}, ensure_ascii=False))
