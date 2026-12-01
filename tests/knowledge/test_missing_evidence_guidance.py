"""Directions to fill gaps come from evidence requirements, not benchmark IDs."""
import json

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.knowledge import domains
from healthzip.knowledge.product import explain_metric
from tests.knowledge.test_v15_retrieval import CONTEXT, REVIEW, add, result


def narrow(w, mid, types, *, identity='narrow', assigned=None, conditions=None):
    vid, sid = add(w, identity=identity, mid=mid, bind=False, assigned=assigned, conditions=conditions)
    domains.link(w, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': mid, 'version': domains.profile_version(mid)}, span_ids=[sid],
        applicability={}, actor='Synthetic', rationale='Only these exact reviewed uses',
        evidence_types=types, review=REVIEW)
    return vid, sid


def shown(item, monkeypatch):
    from healthzip.ui import health_explanation
    monkeypatch.setattr(health_explanation, '_guidance_fixture', {'items': [item]}, raising=False)
    app = AppTest.from_string('from healthzip.ui.health_explanation import _show_reviewed_result, _guidance_fixture\n'
                              '_show_reviewed_result(_guidance_fixture)\n').run(timeout=30)
    assert not app.exception
    return '\n'.join(m.value for m in app.markdown) + '\n' + '\n'.join(c.value for c in app.caption)


@pytest.mark.parametrize('mid,assigned,types', [
    ('STR-12', ['strength'], ['method_assumptions', 'scope_limit']),
    ('BODY-MASS-TREND', ['cardiometabolic'], ['energy_identifiability', 'scope_limit']),
])
def test_definition_gap_points_to_definition_review_and_preserves_legal_part(kb, monkeypatch, mid, assigned, types):
    _, sid = narrow(kb, mid, types, assigned=assigned)
    item = explain_metric(kb, mid, 'explain_metric', result(mid), CONTEXT)
    assert '尚缺这项指标具体测量定义' in shown(item, monkeypatch)
    gap = next(g for g in item['evidence_context']['evidence_gaps'] if g.get('evidence_type') == 'measurement_definition')
    assert gap['kind'] == 'missing_evidence_type'
    guidance = next(g for g in item['evidence_guidance'] if g['kind'] == 'definition_review')
    assert '测量定义' in guidance['message'] and '审核' in guidance['message']
    assert gap in guidance['basis']
    text = shown(item, monkeypatch)
    assert guidance['message'] in text
    assert 'Synthetic public evidence' in text
    assert sid in json.dumps(item['partial_source_explanations'])
    assert '先补充连续记录后再比较' not in item['explanation']['summary']
    assert item['evidence_context']['capability_permissions']['candidate'] is False


def test_population_method_gap_does_not_suggest_more_training_records(kb, monkeypatch):
    mid = 'STR-10'
    narrow(kb, mid, domains.metric_profile(mid)['required_evidence_types'], conditions=[{
        'field': 'population', 'op': 'eq', 'value': 'healthy_adults', 'origin': 'source_scope'}])
    item = explain_metric(kb, mid, 'explain_metric', result(mid), {**CONTEXT, 'population': 'adult_athletes'})
    assert '先补充连续记录后再比较' not in item['explanation']['summary']
    gap = next(g for g in item['evidence_context']['evidence_gaps'] if g.get('field') == 'population')
    assert gap['kind'] == 'applicability_mismatch'
    assert gap['claim_ref']['claim_id'] == 'narrow'
    guidance = next(g for g in item['evidence_guidance'] if g['kind'] == 'applicability_review')
    assert '人群' in guidance['message'] and '已审核方法依据' in guidance['message']
    text = shown(item, monkeypatch)
    assert guidance['message'] in text
    assert '先补充连续记录后再比较' not in item['explanation']['summary']
    assert '记录也不足' in text  # Kept separate from the research-method gap.


def test_usage_gap_is_from_matching_reviewed_source_and_is_not_solved_by_records(kb, monkeypatch):
    mid = 'ENERGY-DEVICE-TOTAL'
    vid, _ = narrow(kb, mid, domains.metric_profile(mid)['required_evidence_types'],
        assigned=['physiology', 'wearable', 'cardiometabolic'], identity='restricted')
    _, legal_sid = narrow(kb, mid, ['measurement_definition'],
        assigned=['physiology', 'wearable', 'cardiometabolic'], identity='legal-definition')
    kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE version_id=?',
        (json.dumps({'index_allowed': True, 'license_id': 'CC-BY-NC-4.0'}), vid))
    kb.lib.sources.commit()
    item = explain_metric(kb, mid, 'explain_metric', result(mid), {**CONTEXT, 'usage_scope': 'commercial'})
    assert '当前用途受来源使用许可限制' in shown(item, monkeypatch)
    gap = next(g for g in item['evidence_context']['evidence_gaps'] if g['kind'] == 'usage_rights')
    assert gap['claim_ref']['claim_id'] == 'restricted'
    assert gap['reason'] == 'noncommercial_scope_required'
    guidance = next(g for g in item['evidence_guidance'] if g['kind'] == 'usage_rights')
    text = shown(item, monkeypatch)
    assert guidance['message'] in text
    assert '许可' in guidance['message'] and '当前用途' in guidance['message']
    assert legal_sid in json.dumps(item['partial_source_explanations'])
    assert '先补充连续记录后再比较' not in item['explanation']['summary']


def test_only_personal_records_missing_keeps_the_valid_record_collection_direction(kb, monkeypatch):
    mid = 'STR-12'
    add(kb, mid=mid)
    item = explain_metric(kb, mid, 'explain_metric', result(mid), CONTEXT)
    assert '个人记录不足' in shown(item, monkeypatch)
    assert item['evidence_context']['status'] == 'evidence_context_supported'
    assert not item['evidence_context']['evidence_gaps']
    personal, = item['evidence_guidance']
    assert personal['kind'] == 'personal_records'
    assert '补充' in personal['message'] and '记录' in personal['message']
    text = shown(item, monkeypatch)
    assert personal['message'] in text
    assert '缺少适用的已审核方法依据' not in text


def test_guidance_does_not_remove_a_known_personal_value(kb):
    mid = 'BODY-MASS-TREND'
    narrow(kb, mid, ['scope_limit', 'energy_identifiability'], assigned=['cardiometabolic'])
    metric = result(mid)
    metric.update(value=70, data_status='partial', valid_n=1, total_n=1)
    item = explain_metric(kb, mid, 'explain_metric', metric, CONTEXT)
    assert '70' in item['explanation']['summary']
    assert '测量定义' in item['explanation']['summary']
    assert not any(g['kind'] == 'personal_records' for g in item['evidence_guidance'])


@pytest.mark.parametrize('rejection', ['rights', 'population'])
def test_rejected_redundant_definition_does_not_explain_a_missing_method(kb, monkeypatch, rejection):
    mid = 'STR-12'
    _, legal = narrow(kb, mid, ['measurement_definition'], identity='legal-definition', assigned=['strength'])
    conditions = ([{'field': 'population', 'op': 'eq', 'value': 'healthy_adults', 'origin': 'source_scope'}]
        if rejection == 'population' else None)
    version, _ = narrow(kb, mid, ['measurement_definition'], identity='redundant-definition',
        assigned=['strength'], conditions=conditions)
    if rejection == 'rights':
        kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE version_id=?',
            (json.dumps({'index_allowed': True, 'license_id': 'CC-BY-NC-4.0'}), version))
        kb.lib.sources.commit()
    context = {**CONTEXT, 'usage_scope': 'commercial', 'population': 'adult_athletes'}
    item = explain_metric(kb, mid, 'explain_metric', result(mid), context)
    evidence = item['evidence_context']
    missing = {gap['evidence_type'] for gap in evidence['evidence_gaps'] if gap['kind'] == 'missing_evidence_type'}
    assert missing == {'method_assumptions', 'scope_limit'}
    assert not any(gap['kind'] in {'usage_rights', 'applicability_mismatch'} for gap in evidence['evidence_gaps'])
    assert legal in json.dumps(item['partial_source_explanations'])
    visible = shown(item, monkeypatch)
    assert '尚缺适用于该问题的已审核方法依据' in visible
    assert '当前用途受来源使用许可限制' not in visible
    assert '当前人群缺少适用的已审核方法依据' not in visible
