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


def scoped_claim(kb, identity, needs, relation="supports", required_context=None, edge_context=None, binding_complete=True, claim_conditions=None):
    sid = claim(kb, identity, [], topic='SLEEP-STRENGTH', bind=False, conditions=claim_conditions)
    bindings = [{key: topics.ANSWER_NEEDS[need][key] for key in ('question', 'target_claim')} | {
        'relation': relation, 'required_context': required_context or {}, 'answer_complete': binding_complete, 'target_coverage_complete': binding_complete,
        'rationale': 'Synthetic exact subclaim support only.'} for need in needs]
    domains.link(kb, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability=edge_context or {}, actor='Synthetic', rationale='Exact topic use',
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
        'retrieval': {'answer_status': {'acute_sleep_exposure_scope': {'excluded': [
            {'claim_id': 'exact-exposure', 'reason': 'source_usage_scope_not_permitted'}]}}}}})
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


@pytest.mark.parametrize('relation,status,label', [
    ('refutes', 'refuted_source_context', '来源反驳'),
    ('qualifies', 'qualified_source_context', '来源限定'),
])
def test_exact_binding_direction_is_preserved_in_substantive_answer(kb, relation, status, label):
    scoped_claim(kb, 'directional-study', ['acute_sleep_exposure_scope'], relation)
    evidence = retrieve(kb)
    result = sleep_strength_receipt(facts(), evidence)
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == status
    assert check['relations'] == [relation]
    assert label in result['statements'][0]['statement']
    assert result['statements'][0]['relations'] == [relation]
    assert 'directional-study' in result['statements'][0]['citations'][0]['span_id']
    assert evidence['SLEEP-STRENGTH']['retrieval']['answer_status']['acute_sleep_exposure_scope']['status'] == 'available'


def test_opposite_exact_bindings_conflict_without_explicit_conflict_edge(kb):
    scoped_claim(kb, 'positive', ['acute_sleep_exposure_scope'])
    scoped_claim(kb, 'negative', ['acute_sleep_exposure_scope'], 'refutes')
    evidence = retrieve(kb)
    result = sleep_strength_receipt(facts(), evidence)
    reverse = deepcopy(evidence)
    reverse['SLEEP-STRENGTH']['items'].reverse()
    reversed_result = sleep_strength_receipt(facts(), reverse)
    assert reversed_result['source_status'] == result['source_status']
    assert {s['claim_id'] for s in reversed_result['statements']} == {'positive', 'negative'}
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'conflicting_evidence'
    assert check['relations'] == ['refutes', 'supports']
    assert {r['claim_id'] for r in check['claim_refs']} == {'positive', 'negative'}
    assert {s['claim_id'] for s in result['statements']} == {'positive', 'negative'}
    assert all('相反证据' in s['statement'] for s in result['statements'])
    assert result['checks'][-1]['status'] == 'described'


def test_opposite_relation_with_mismatched_scope_is_not_a_conflict(kb):
    scoped_claim(kb, 'in-scope', ['acute_sleep_exposure_scope'])
    scoped_claim(kb, 'outside', ['acute_sleep_exposure_scope'], 'refutes', {'population': 'children'})
    result = sleep_strength_receipt(facts(), retrieve(kb))
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'supported_source_context'
    assert {r['claim_id'] for r in check['claim_refs']} == {'in-scope'}


def test_unrelated_usage_exclusion_does_not_explain_missing_subclaims():
    evidence = {'status': 'no_applicable_sources', 'retrieval': {'excluded': [
        {'claim_id': 'unrelated-copyright', 'reason': 'source_usage_scope_not_permitted'}]}}
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    assert result['source_status'] == 'no_applicable_claim'
    assert all(c['status'] != 'no_usage_rights' for c in result['checks'])


def test_rights_exclusion_is_bound_to_its_exact_subclaim(kb):
    import json
    scoped_claim(kb, 'restricted-exposure', ['acute_sleep_exposure_scope'])
    kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
        (json.dumps({'index_allowed': True, 'license_id': 'CC-BY-NC-4.0'}), 'restricted-exposure'))
    kb.lib.sources.commit()
    evidence = topics.question_sources(kb, 'SLEEP-STRENGTH', context={'usage_scope': 'commercial'})
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    checks = {c['check']: c for c in result['checks']}
    assert checks['research_exposure']['status'] == 'no_usage_rights'
    assert checks['target_outcome']['status'] == checks['sleep_measurement']['status'] == 'no_applicable_claim'
    excluded = evidence['retrieval']['answer_status']['acute_sleep_exposure_scope']['excluded']
    assert {x['claim_id'] for x in excluded} == {'restricted-exposure'}


@pytest.mark.parametrize('period', ['week', 'month'])
def test_refutation_through_real_retrieval_normal_report_freeze_read_and_download(kb, tmp_path, monkeypatch, period):
    import json
    from contextlib import closing

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
    from tests.sleep_strength_fixture import make_sleep_strength

    original = KnowledgeWorkbench
    monkeypatch.setattr('healthzip.knowledge.KnowledgeWorkbench', lambda *a, **kw:
        original(*a, **{**kw, 'environment_kind': 'synthetic_test'}))
    sid = scoped_claim(kb, 'refuting-original', ['recorded_sleep_measurement_scope',
        'acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope'], 'refutes')
    path = tmp_path / 'synthetic-training.sqlite3'
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period=period, knowledge_root=kb.lib.root)
        receipt = report['sleep_strength_evidence']['sleep_strength']
        assert receipt['source_status'] == 'complete_source_context'
        assert {c['status'] for c in receipt['checks'][:-1]} == {'refuted_source_context'}
        assert '来源反驳' in report['markdown']
        assert 'Synthetic applicable explanation refuting-original.' in report['markdown']
        assert topics.ANSWER_NEEDS['acute_sleep_exposure_scope']['target_claim']['proposition'] in report['markdown']
        assert '来源支持：Synthetic applicable explanation refuting-original.' not in report['markdown']
        assert {c['span_id'] for ref in receipt['source_claim_refs'] for c in ref['citations']} == {sid}
        frozen_bytes = report['markdown'].encode()
        loaded = load_report(repo, report['report_id'], include_details=True)
        assert loaded['markdown'].encode() == frozen_bytes
        audit = json.loads(json.dumps(audit_bundle(repo, report['report_id'])))
        assert reconstruct_report(audit) == loaded
        assert loaded['sleep_strength_evidence']['sleep_strength']['statements'][0]['relations'] == ['refutes']
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string(f"""
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.ui.review_page import _render_sleep_strength_observations
with closing(Repository({str(path)!r})) as repo:
    report = load_report(repo, {report['report_id']!r})
    _render_sleep_strength_observations(repo, report, report['multi_period'], 'r1-normal')
""").run(timeout=30)
    assert not app.exception
    button = next(b for b in app.button if b.key.startswith('sleep_strength_fact:'))
    button.click().run(timeout=30)
    assert not app.exception
    visible = '\n'.join(m.value for m in app.markdown)
    assert '来源反驳' in visible
    assert topics.ANSWER_NEEDS['acute_sleep_exposure_scope']['target_claim']['proposition'] in visible
    assert 'Synthetic applicable explanation refuting-original.' in visible
    assert any('Synthetic original refuting-original' in c.value and '第 4 页' in c.value for c in app.caption)
    receipts = [json.loads(j.value) for j in app.json if 'source_claim_refs' in j.value]
    assert receipts and receipts[0]['source_claim_refs'][0]['citations'][0]['span_id'] == sid
    assert receipts[0]['statements'][0]['relations'] == ['refutes']



def test_endurance_binding_cannot_answer_strength_target(kb):
    sid = claim(kb, 'endurance-only', [], topic='SLEEP-STRENGTH', bind=False)
    spec = deepcopy(topics.ANSWER_NEEDS['acute_sleep_task_outcome_scope'])
    spec['target_claim']['scope']['outcome'] = 'endurance_only'
    domains.link(kb, origin={'type': 'claim', 'id': 'endurance-only', 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability={}, actor='Synthetic', rationale='Endurance scope only',
        evidence_types=['comparison'], review=REVIEW,
        answer_bindings=[{key: spec[key] for key in ('question', 'target_claim')} | {
            'relation': 'supports', 'answer_complete': True, 'target_coverage_complete': True,
            'rationale': 'No transfer to strength outcomes.'}])
    data = facts()
    result = sleep_strength_receipt(data, retrieve(kb))
    check = next(c for c in result['checks'] if c['check'] == 'target_outcome')
    assert check['status'] == 'no_applicable_claim'
    assert not result['statements']
    assert result['checks'][-1]['status'] == 'described'
    assert data['value']['groups'][0]['median_difference'] == -1


def test_incomplete_qualification_remains_readable_without_complete_answer(kb):
    sid = claim(kb, 'partial-qualification', [], topic='SLEEP-STRENGTH', bind=False)
    spec = topics.ANSWER_NEEDS['acute_sleep_task_outcome_scope']
    domains.link(kb, origin={'type': 'claim', 'id': 'partial-qualification', 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability={}, actor='Synthetic', rationale='Only conditional material',
        evidence_types=['comparison'], review=REVIEW,
        answer_bindings=[{key: spec[key] for key in ('question', 'target_claim')} | {
            'relation': 'qualifies', 'answer_complete': False, 'target_coverage_complete': False,
            'rationale': 'Only endurance boundary; whole strength target is not answered.'}])
    evidence = retrieve(kb)
    assert evidence['SLEEP-STRENGTH']['retrieval']['answer_status']['acute_sleep_task_outcome_scope']['status'] != 'available'
    result = sleep_strength_receipt(facts(), evidence)
    check = next(c for c in result['checks'] if c['check'] == 'target_outcome')
    assert check['status'] == 'qualified_partial_source_context'
    assert result['source_status'] == 'partial_source_context'
    assert result['status'] == 'partial_answer'
    assert '来源限定' in result['statements'][0]['statement']
    assert result['statements'][0]['citations'][0]['span_id'] == sid



def test_inapplicable_exact_edge_is_not_misattributed_to_rights(kb):
    import json
    scoped_claim(kb, 'children-exposure', ['acute_sleep_exposure_scope'],
                 edge_context={'population': 'children'})
    kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
        (json.dumps({'index_allowed': True, 'license_id': 'CC-BY-NC-4.0'}), 'children-exposure'))
    kb.lib.sources.commit()
    evidence = topics.question_sources(kb, 'SLEEP-STRENGTH', context={
        'usage_scope': 'commercial', 'population': 'adults'})
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'no_applicable_claim'
    assert check['reason'] == 'scope_mismatch:population'
    assert not result['source_claim_refs']
    assert result['checks'][-1]['status'] == 'described'



def test_complete_qualification_is_not_overwritten_by_partial_refutation(kb):
    scoped_claim(kb, 'complete-limit', ['acute_sleep_exposure_scope'], 'qualifies')
    scoped_claim(kb, 'partial-negative', ['acute_sleep_exposure_scope'], 'refutes', binding_complete=False)
    result = sleep_strength_receipt(facts(), retrieve(kb))
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'qualified_source_context'
    assert check['complete_relations'] == ['qualifies']
    assert check['partial_relations'] == ['refutes']
    negative = next(s for s in result['statements'] if s['claim_id'] == 'partial-negative')
    assert '来源部分反驳' in negative['statement']


@pytest.mark.parametrize('positive_count', [7, 22])
def test_display_budget_cannot_hide_known_reverse_direction(kb, positive_count):
    needs = ['recorded_sleep_measurement_scope', 'acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope']
    for i in range(positive_count):
        scoped_claim(kb, f'positive-{i}', needs)
    negative = scoped_claim(kb, 'zz-negative', needs, 'refutes')
    evidence = retrieve(kb)['SLEEP-STRENGTH']
    assert len(evidence['evidence_spans']) <= 6
    assert evidence['retrieval']['supplemental_pass'] is None
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    assert result['source_status'] == 'conflicting_evidence'
    assert all(c['status'] == 'conflicting_evidence' for c in result['checks'][:-1])
    assert 'zz-negative' in {ref['claim_id'] for ref in result['source_claim_refs']}
    assert any(negative == c['span_id'] for ref in result['source_claim_refs'] for c in ref['citations'])
    assert result['direction_notes'] and all('不能宣布单向成立' in n for n in result['direction_notes'])


def test_oversized_opposite_groups_freeze_disagreement_and_citations_without_extra_text_budget(kb):
    from healthzip.knowledge import vector_index
    for relation in ('supports', 'refutes'):
        identity = 'wide-' + relation
        kb.lib.seed({'sources': [{'source_id': identity, 'title': 'Synthetic ' + identity,
            'canonical_url': 'https://example.invalid/' + identity, 'corpus_roles': ['research']}]}, {'cards': []})
        vid = kb.lib.record_version(identity, identity.encode(), 'fulltext', {}, {},
            {'index_allowed': True, 'license_id': 'CC0'}, 'matched',
            [{'text': topics.profile('SLEEP-STRENGTH')['query'] + f' complete part {i}',
              'locator': {'page': i+1}} for i in range(7)], 'wide-fixture')
        spans = [vid + ':s' + str(i).zfill(5) for i in range(7)]
        kb.review_claim({'claim_id': identity, 'version': '1', 'statement': 'Synthetic scoped seven-part review.',
            'scope': {'population': 'same'}, 'conditions': [], 'limitations': ['All seven parts are necessary.'],
            'evidence_links': [{'source_id': identity, 'source_version_id': vid, 'span_ids': spans}]}, REVIEW)
        vector_index.register_spans(kb, vid, ['wearable'], assignment_status='content_checked')
        need = topics.ANSWER_NEEDS['acute_sleep_exposure_scope']
        domains.link(kb, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
            target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
            span_ids=spans, applicability={}, actor='Synthetic', rationale='Whole reviewed group only',
            evidence_types=['comparison'], review=REVIEW, answer_bindings=[
                {key: need[key] for key in ('question', 'target_claim')} | {'relation': relation,
                 'answer_complete': True, 'target_coverage_complete': True, 'rationale': 'Exact seven-part direction.'}])
    evidence = retrieve(kb)['SLEEP-STRENGTH']
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    assert result['source_status'] == 'conflicting_evidence'
    assert not result['statements']
    assert result['direction_notes']
    assert {r['claim_id'] for r in result['source_claim_refs']} == {'wide-supports', 'wide-refutes'}
    assert {r['relations'][0] for r in result['source_claim_refs']} == {'supports', 'refutes'}
    assert len({c['span_id'] for r in result['source_claim_refs'] for c in r['citations']}) == 14
    assert len(evidence['evidence_spans']) <= 12
    assert 'wide-refutes' in {r['claim_id'] for r in evidence['claim_reviews']}



def test_claim_context_rejection_precedes_its_source_rights_exclusion(kb):
    import json
    scoped_claim(kb, 'children-claim', ['acute_sleep_exposure_scope'], claim_conditions=[{
        'field': 'population', 'op': 'eq', 'value': 'children', 'origin': 'source_scope'}])
    kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
        (json.dumps({'index_allowed': False, 'license_id': 'CC0'}), 'children-claim'))
    kb.lib.sources.commit()
    evidence = topics.question_sources(kb, 'SLEEP-STRENGTH', context={'population': 'adults'})
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'no_applicable_claim'
    assert check['reason'] == 'scope_mismatch:population'


def test_outside_frozen_binding_cannot_explain_absence_as_rights_failure(kb):
    import json

    from healthzip.knowledge import metric_retrieval
    metric_retrieval.freeze_index(kb, 'before-exact-binding')
    scoped_claim(kb, 'new-exact-binding', ['acute_sleep_exposure_scope'])
    kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
        (json.dumps({'index_allowed': False, 'license_id': 'CC0'}), 'new-exact-binding'))
    kb.lib.sources.commit()
    evidence = topics.question_sources(kb, 'SLEEP-STRENGTH', release_id='before-exact-binding')
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    check = next(c for c in result['checks'] if c['check'] == 'research_exposure')
    assert check['status'] == 'no_applicable_claim'
    assert not evidence['retrieval']['answer_status']['acute_sleep_exposure_scope']['excluded']



def test_whole_direction_plan_uses_the_smaller_eligible_group_to_preserve_both(kb):
    from healthzip.knowledge import vector_index
    for identity, relation, width in [('a-large-positive', 'supports', 4),
                                       ('b-negative', 'refutes', 4), ('z-small-positive', 'supports', 1)]:
        kb.lib.seed({'sources': [{'source_id': identity, 'title': identity,
            'canonical_url': 'https://example.invalid/' + identity, 'corpus_roles': ['research']}]}, {'cards': []})
        vid = kb.lib.record_version(identity, identity.encode(), 'fulltext', {}, {},
            {'index_allowed': True, 'license_id': 'CC0'}, 'matched',
            [{'text': topics.profile('SLEEP-STRENGTH')['query'] + f' part {i}'} for i in range(width)], 'fit-fixture')
        spans = [vid + ':s' + str(i).zfill(5) for i in range(width)]
        kb.review_claim({'claim_id': identity, 'version': '1', 'statement': 'All exact parts are necessary.',
            'scope': {'population': 'same'}, 'conditions': [], 'limitations': ['Synthetic whole-group fixture.'],
            'evidence_links': [{'source_id': identity, 'source_version_id': vid, 'span_ids': spans}]}, REVIEW)
        vector_index.register_spans(kb, vid, ['wearable'], assignment_status='content_checked')
        need = topics.ANSWER_NEEDS['acute_sleep_exposure_scope']
        domains.link(kb, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
            target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
            span_ids=spans, applicability={}, actor='Synthetic', rationale='Whole exact group',
            evidence_types=['measurement', 'comparison', 'mechanism_or_exception'], review=REVIEW,
            answer_bindings=[{key: need[key] for key in ('question', 'target_claim')} | {
                'relation': relation, 'answer_complete': True, 'target_coverage_complete': True,
                'rationale': 'Exact target, all parts required.'}])
    evidence = topics.question_sources(kb, 'SLEEP-STRENGTH', k=6, include_evidence=True)
    assert {'b-negative', 'z-small-positive'} <= {i['claim_id'] for i in evidence['items']}
    assert len(evidence['evidence_spans']) <= 6
    assert evidence['retrieval']['supplemental_pass'] is None
    result = sleep_strength_receipt(facts(), {'SLEEP-STRENGTH': evidence})
    assert next(c for c in result['checks'] if c['check'] == 'research_exposure')['status'] == 'conflicting_evidence'
