"""Actual topic retrieval scopes cannot become individual sleep prescriptions."""
from copy import deepcopy

import pytest

from healthzip.knowledge import KnowledgeWorkbench, domains, topics
from healthzip.knowledge.sleep_strength import sleep_strength_receipt
from tests.integration.test_followup_report_evidence import REVIEW, claim, edge


@pytest.fixture
def kb(tmp_path):
    library = KnowledgeWorkbench(tmp_path / 'knowledge', environment_kind='synthetic_test')
    yield library
    library.close()


def facts():
    return {'fact_id': 'frozen-sleep-pairing', 'value': {'groups': [
        {'paired_session_count': 6, 'distinct_sleep_nights': 6, 'median_difference': -1,
         'counterexamples': [{'date': '2026-11-17', 'reps': 10}]}]}}


def scoped_claim(kb, identity, needs):
    sid = claim(kb, identity, [], topic='SLEEP-STRENGTH', bind=False)
    bindings = [{key: topics.ANSWER_NEEDS[need][key] for key in ('question', 'target_claim')} | {
        'relation': 'supports', 'answer_complete': True, 'target_coverage_complete': True,
        'rationale': 'Synthetic exact subclaim support only.'} for need in needs]
    domains.link(kb, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability={}, actor='Synthetic', rationale='Exact topic use',
        evidence_types=['measurement', 'comparison', 'mechanism_or_exception'],
        review=REVIEW, answer_bindings=bindings)
    return sid


def retrieve(kb):
    return {'SLEEP-STRENGTH': topics.question_sources(kb, 'SLEEP-STRENGTH', include_evidence=True)}


def test_retrieved_title_and_purpose_do_not_cover_missing_exposure_or_outcome(kb):
    claim(kb, 'generic-sleep-method', ['measurement', 'comparison', 'mechanism_or_exception'], topic='SLEEP-STRENGTH')
    result = sleep_strength_receipt(facts(), retrieve(kb))
    checks = {c['check']: c for c in result['checks']}
    assert checks['sleep_measurement']['status'] == 'no_applicable_claim'
    assert checks['research_exposure']['status'] == checks['target_outcome']['status'] == 'no_applicable_claim'
    assert checks['personal_pairing']['status'] == 'described'
    assert result['status'] == 'partial_answer'
    assert result['personal_cause_allowed'] is result['numeric_training_decision_allowed'] is False
    assert result['stages'][4]['additional_queries'] == 0


def test_complete_scoped_source_support_preserves_description_and_freezes_refs(kb):
    scoped_claim(kb, 'acute-task-limits', ['recorded_sleep_measurement_scope', 'acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope'])
    data, evidence = facts(), retrieve(kb)
    before = deepcopy((data, evidence))
    result = sleep_strength_receipt(data, evidence)
    assert (data, evidence) == before
    assert result['status'] == 'descriptive_answer'
    assert result['source_status'] == 'complete_source_context'
    assert {r['claim_id'] for r in result['source_claim_refs']} == {'acute-task-limits'}
    saved = deepcopy(result)
    kb.core_state('claim', 'acute-task-limits', '1', 'revoked', actor='Synthetic', rationale='Source correction')
    assert sleep_strength_receipt(data, retrieve(kb))['source_status'] == 'no_applicable_claim'
    assert result == saved
    assert result['personal_cause_allowed'] is False


def test_personal_counterexample_and_source_conflict_stay_separate(kb):
    left = scoped_claim(kb, 'acute-task-limits', ['acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope'])
    right = claim(kb, 'disputed-study', [], topic='SLEEP-STRENGTH', bind=False)
    edge(kb, 'acute-task-limits', 'disputed-study', 'conflicts_with', [left, right])
    result = sleep_strength_receipt(facts(), retrieve(kb))
    checks = {c['check']: c for c in result['checks']}
    assert checks['research_exposure']['status'] == checks['target_outcome']['status'] == 'conflicting_evidence'
    assert checks['personal_pairing']['status'] == 'described'
    assert result['stages'][5]['conflicts']
    assert result['status'] == 'partial_answer'


def test_no_records_and_service_failure_have_distinct_states():
    result = sleep_strength_receipt({'value': {'groups': []}}, {'SLEEP-STRENGTH': {'status': 'service_error'}})
    assert result['status'] == 'no_comparable_records'
    assert result['source_status'] == 'service_failure'
    assert result['stages'][6]['external_model_calls'] == 0


def test_partial_source_answer_remains_substantive_without_personal_causality(kb):
    scoped_claim(kb, 'acute-exposure-only', ['acute_sleep_exposure_scope'])
    result = sleep_strength_receipt(facts(), retrieve(kb))
    checks = {c['check']: c for c in result['checks']}
    assert checks['research_exposure']['status'] == 'supported_source_context'
    assert checks['target_outcome']['status'] == 'no_applicable_claim'
    assert result['status'] == 'partial_answer'
    assert result['source_claim_refs'][0]['citations'][0]['locator']['page'] == 4


def test_display_window_adds_fixed_public_question_without_fabricating_this_week(kb, monkeypatch):
    from healthzip.workflows.reports import append_sleep_strength_question, period_questions
    scoped_claim(kb, 'acute-exposure-only', ['acute_sleep_exposure_scope'])
    original = KnowledgeWorkbench
    monkeypatch.setattr('healthzip.knowledge.KnowledgeWorkbench', lambda root:
                        original(root, environment_kind='synthetic_test'))
    monkeypatch.setattr('healthzip.analytics.body_metrics.analyze_questions', lambda *a, **kw: [
        {'id': 'W6', 'report_status': 'missing_data', 'rows': [], 'observation': '本周无配对。'}])
    current = {'window_start': '2026-11-23T00:00:00+08:00',
               'window_end': '2026-11-30T00:00:00+08:00',
               'cutoff_time': '2026-11-30T00:00:00+08:00', 'timezone': 'Asia/Shanghai'}
    result = period_questions(None, current, period='week', knowledge_root=kb.lib.root,
                              cycle_enabled=False)
    append_sleep_strength_question(result, facts(), kb.lib.root)
    assert result[0]['report_status'] == 'missing_data' and result[0]['rows'] == []
    assert result[0]['evidence']['status'] == 'not_requested'
    assert len(result) == 2
    append_sleep_strength_question(result, facts(), kb.lib.root)
    assert len(result) == 2
    assert result[1]['evidence_fact_refs'] == ['frozen-sleep-pairing']
    assert result[1]['evidence_scope'] == 'sleep_strength_display_window'
    assert result[1]['evidence']['retrieval']['answer_status']['acute_sleep_exposure_scope']['status'] == 'available'


@pytest.mark.parametrize('status,expected', [('service_failure', 'service_failure'),
                                            ('not_configured', 'source_unavailable')])
def test_knowledge_failures_do_not_erase_personal_answer(status, expected):
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': {'status': status, 'reason': 'known_failure'}})
    assert result['source_status'] == expected
    assert result['status'] == 'partial_answer'
    assert result['checks'][-1]['status'] == 'described'


def test_license_rejection_is_distinct_from_absent_claim():
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': {'status': 'no_applicable_sources',
        'retrieval': {'excluded': [{'reason': 'source_usage_scope_not_permitted'}]}}})
    assert result['source_status'] == 'no_usage_rights'
    assert result['statements'] == []


@pytest.mark.parametrize('evidence,state,reason', [
    ({}, 'not_requested', 'not_requested'),
    ({'status': 'not_configured', 'reason': 'missing_library'}, 'unavailable', 'missing_library'),
    ({'status': 'service_failure', 'reason': 'TimeoutError'}, 'failed', 'TimeoutError'),
    ({'status': 'available', 'retrieval': {'audit_id': 'actual-query', 'requested_mode': 'lexical',
                                        'requested_k': 6}}, 'executed', None),
])
def test_s4_reports_actual_dedicated_query_state(evidence, state, reason):
    result = sleep_strength_receipt(facts(), {'W1': {'status': 'available'}, 'SLEEP-STRENGTH': evidence})
    stage = next(s for s in result['stages'] if s['stage'] == 'S4')
    assert stage['state'] == state and stage['reason'] == reason
    assert stage['query_refs'] == ([{'question_id': 'SLEEP-STRENGTH', 'pass': 'initial',
        'audit_id': 'actual-query', 'mode': 'lexical', 'k': 6}] if state == 'executed' else [])
