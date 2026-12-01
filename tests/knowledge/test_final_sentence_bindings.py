"""One reviewed source must retain each exact target's independent direction."""
from copy import deepcopy

import pytest

from healthzip.knowledge import KnowledgeWorkbench, domains, topics
from healthzip.knowledge.sleep_strength import sleep_strength_receipt
from tests.integration.test_followup_report_evidence import REVIEW, claim
from tests.knowledge.test_sleep_strength_receipt import facts

NEEDS = ('recorded_sleep_measurement_scope', 'acute_sleep_exposure_scope', 'acute_sleep_task_outcome_scope')
DIRECTIONS = ('supports', 'refutes', 'qualifies')
CONDITION = {'metric_evidence.direct_rir_only': False}


@pytest.fixture
def library(tmp_path):
    w = KnowledgeWorkbench(tmp_path / 'sentence-public', environment_kind='synthetic_test')
    yield w
    w.close()


def multi_target_source(w, *, condition=None, complete=True):
    sid = claim(w, 'one-reviewed-source', [], topic='SLEEP-STRENGTH', bind=False)
    bindings = []
    for need, relation in zip(NEEDS, DIRECTIONS):
        spec = topics.ANSWER_NEEDS[need]
        bindings.append({key: deepcopy(spec[key]) for key in ('question', 'target_claim')} | {
            'relation': relation, 'answer_complete': complete, 'target_coverage_complete': complete,
            'required_context': (CONDITION if condition is None else condition) if relation == 'qualifies' else {},
            'rationale': 'Reviewed direction for this exact scoped target only.'})
    domains.link(w, origin={'type': 'claim', 'id': 'one-reviewed-source', 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability={}, actor='Synthetic', rationale='Three independently reviewed target directions',
        evidence_types=['measurement', 'comparison', 'mechanism_or_exception'], review=REVIEW, answer_bindings=bindings)
    return sid


def retrieved(w):
    return {'SLEEP-STRENGTH': topics.question_sources(w, 'SLEEP-STRENGTH', include_evidence=True)}


def assert_exact_sentence_rows(receipt, sid):
    rows = [s for s in receipt['statements'] if s['claim_id'] == 'one-reviewed-source']
    assert len(rows) == 3
    expected = {(topics.ANSWER_NEEDS[n]['target_claim']['proposition'], r, sid) for n, r in zip(NEEDS, DIRECTIONS)}
    assert {(s['target_claim']['proposition'], s['relation'], s['citations'][0]['span_id']) for s in rows} == expected
    for row in rows:
        judgment, = row['target_judgments']
        assert judgment['target_claim'] == row['target_claim']
        assert judgment['relations'] == [row['relation']]
        assert row['answer_complete'] is row['target_coverage_complete'] is True
        assert row['target_claim']['proposition'] in row['statement']
        assert row['required_context'] == (CONDITION if row['relation'] == 'qualifies' else {})
        label = {'supports': '来源支持命题', 'refutes': '来源反驳命题', 'qualifies': '来源限定命题'}[row['relation']]
        assert row['statement'].startswith(label + '“' + row['target_claim']['proposition'] + '”')
        assert 'Synthetic original one-reviewed-source' in row['statement']
    qualifier, = [r for r in rows if r['relation'] == 'qualifies']
    assert '限定条件：直接RIR记录条件=否' in qualifier['statement']
    assert len([s for s in receipt['source_contexts'] if s['claim_id'] == 'one-reviewed-source']) == 1


def test_same_source_three_targets_keep_exact_sentences_conditions_and_identity(library):
    sid = multi_target_source(library)
    receipt = sleep_strength_receipt(facts(), retrieved(library))
    assert_exact_sentence_rows(receipt, sid)


def test_contrary_source_changes_only_its_exact_target_and_order_is_equivalent(library):
    from tests.knowledge.test_sleep_strength_receipt import scoped_claim
    sid = multi_target_source(library)
    opposite = scoped_claim(library, 'opposite-A', [NEEDS[0]], 'refutes')
    evidence = retrieved(library)
    first = sleep_strength_receipt(facts(), evidence)
    reverse = deepcopy(evidence)
    reverse['SLEEP-STRENGTH']['items'].reverse()
    second = sleep_strength_receipt(facts(), reverse)
    for receipt in (first, second):
        assert_exact_sentence_rows(receipt, sid)
        checks = {c['check']: c for c in receipt['checks']}
        assert checks['sleep_measurement']['status'] == 'conflicting_evidence'
        assert checks['research_exposure']['status'] == 'refuted_source_context'
        assert checks['target_outcome']['status'] == 'qualified_source_context'
        a_rows = [r for r in receipt['statements'] if r['target_claim'] == topics.ANSWER_NEEDS[NEEDS[0]]['target_claim']]
        assert {(r['relation'], r['citations'][0]['span_id']) for r in a_rows} == {('supports', sid), ('refutes', opposite)}
        assert all(r['conflicted'] is True for r in a_rows)
        assert all(r['conflicted'] is False for r in receipt['statements'] if r['target_claim'] != topics.ANSWER_NEEDS[NEEDS[0]]['target_claim'])
    def normalize(receipt):
        return sorted((s['statement'], s['relation'], s['target_claim']['proposition'], s['citations'][0]['span_id'])
                      for s in receipt['statements'])
    assert normalize(first) == normalize(second)


def test_unmet_condition_does_not_erase_the_other_target_directions(library):
    multi_target_source(library, condition={'metric_evidence.direct_rir_only': True})
    receipt = sleep_strength_receipt(facts(), retrieved(library))
    rows = [r for r in receipt['statements'] if r['claim_id'] == 'one-reviewed-source']
    assert {(r['target_claim']['proposition'], r['relation']) for r in rows} == {
        (topics.ANSWER_NEEDS[NEEDS[0]]['target_claim']['proposition'], 'supports'),
        (topics.ANSWER_NEEDS[NEEDS[1]]['target_claim']['proposition'], 'refutes')}


def test_same_target_partial_and_complete_rows_keep_individual_coverage(library):
    sid = multi_target_source(library, complete=False)
    spec = topics.ANSWER_NEEDS[NEEDS[0]]
    domains.link(library, origin={'type': 'claim', 'id': 'one-reviewed-source', 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
        span_ids=[sid], applicability={}, actor='Synthetic', rationale='An additional full judgment for A only',
        evidence_types=['measurement'], review=REVIEW, answer_bindings=[
            {key: deepcopy(spec[key]) for key in ('question', 'target_claim')} | {'relation': 'supports',
             'answer_complete': True, 'target_coverage_complete': True, 'rationale': 'A is fully covered.'}])
    receipt = sleep_strength_receipt(facts(), retrieved(library))
    rows = [r for r in receipt['statements'] if r['target_claim'] == spec['target_claim']]
    assert {(r['answer_complete'], r['target_coverage_complete']) for r in rows} == {(True, True), (False, False)}
    full = next(r for r in rows if r['answer_complete'])
    partial = next(r for r in rows if not r['answer_complete'])
    assert full['statement'].startswith('来源支持命题“' + spec['target_claim']['proposition'] + '”')
    assert partial['statement'].startswith('来源部分支持命题“' + spec['target_claim']['proposition'] + '”')
    assert all(r['citations'][0]['span_id'] == sid for r in rows)


@pytest.mark.parametrize('period', ['week', 'month'])
@pytest.mark.parametrize('change', ['revoked', 'rights'])
def test_normal_frozen_report_page_and_signed_download_keep_each_target_source(library, tmp_path, monkeypatch, period, change):
    import json
    from contextlib import closing

    from streamlit.testing.v1 import AppTest

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
    from tests.sleep_strength_fixture import make_sleep_strength

    sid = multi_target_source(library)
    original = KnowledgeWorkbench
    monkeypatch.setattr('healthzip.knowledge.KnowledgeWorkbench', lambda *a, **kw:
        original(*a, **{**kw, 'environment_kind': 'synthetic_test'}))
    path = tmp_path / 'sentence-health.sqlite3'
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period=period, knowledge_root=library.root)
        receipt = report['sleep_strength_evidence']['sleep_strength']
        assert_exact_sentence_rows(receipt, sid)
        for sentence in receipt['statements']:
            assert report['markdown'].count(sentence['statement']) == 1
        assert report['markdown'].count('Synthetic applicable explanation one-reviewed-source.') == 1
        signed = repo.one('SELECT markdown FROM joint_period_report WHERE report_id=?', (report['report_id'],))[0].encode()
        assert signed == report['markdown'].encode()
        assert load_report(repo, report['report_id'])['markdown'].encode() == signed
        detailed = load_report(repo, report['report_id'], include_details=True)
        assert reconstruct_report(json.loads(json.dumps(audit_bundle(repo, report['report_id'])))) == detailed
    script = f'''from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.ui.review_page import _render_readable_report
with closing(Repository({str(path)!r})) as repo:
    report=load_report(repo,{report['report_id']!r})
    _render_readable_report(report,'final-sentence',repo=repo)
'''
    app = AppTest.from_string(script).run(timeout=60)
    assert not app.exception
    body = '\n'.join(m.value for m in app.markdown)
    for sentence in receipt['statements']:
        assert sentence['statement'] in body
    next(b for b in app.button if b.key.startswith('sleep_strength_fact:')).click().run(timeout=60)
    assert not app.exception
    expanded = '\n'.join(m.value for m in app.markdown)
    for sentence in receipt['statements']:
        assert sentence['statement'] in expanded
    receipts = [json.loads(j.value) for j in app.json if 'target_judgments' in j.value]
    assert receipts
    assert_exact_sentence_rows(receipts[0], sid)
    # Changes to current authority do not rewrite a signed target/source mapping.
    with closing(Repository(path)) as repo:
        if change == 'revoked':
            library.core_state('claim', 'one-reviewed-source', '1', 'revoked', actor='Synthetic', rationale='Later source review withdrawn')
        else:
            library.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
                (json.dumps({'index_allowed': False, 'license_id': 'CC0'}), 'one-reviewed-source'))
            library.lib.sources.commit()
        assert load_report(repo, report['report_id'])['markdown'].encode() == signed
        current = sleep_strength_receipt(facts(), retrieved(library))
        assert not current['statements']
        assert receipt['statements'][0]['answer_complete'] is True


def test_same_claim_two_edges_keep_each_targets_own_original_locator(library):
    from healthzip.knowledge import vector_index
    identity = 'two-locator-source'
    library.lib.seed({'sources': [{'source_id': identity, 'title': 'Two-location source',
        'canonical_url': 'https://example.invalid/two-locator', 'corpus_roles': ['research']}]}, {'cards': []})
    vid = library.lib.record_version(identity, b'Two synthetic original paragraphs', 'fulltext', {}, {},
        {'index_allowed': True, 'license_id': 'CC0'}, 'matched', [
            {'text': topics.profile('SLEEP-STRENGTH')['query'] + ' Paragraph A.', 'locator': {'page': 1}},
            {'text': topics.profile('SLEEP-STRENGTH')['query'] + ' Paragraph B.', 'locator': {'page': 2}}], 'two-locator-fixture')
    spans = [vid + ':s00000', vid + ':s00001']
    library.review_claim({'claim_id': identity, 'version': '1', 'statement': 'Two independently located assertions.',
        'scope': {'population': '成年人', 'exposure': '急性对照条件', 'outcome': '上肢工作组表现'},
        'conditions': [], 'limitations': ['Synthetic only'],
        'evidence_links': [{'source_id': identity, 'source_version_id': vid, 'span_ids': spans}]}, REVIEW)
    vector_index.register_spans(library, vid, ['wearable'], assignment_status='content_checked')
    for need, relation, sid in zip(NEEDS[:2], DIRECTIONS[:2], spans):
        spec = topics.ANSWER_NEEDS[need]
        domains.link(library, origin={'type': 'claim', 'id': identity, 'version': '1'}, relation='limits',
            target={'type': 'metric', 'id': 'SLEEP-STRENGTH', 'version': domains.profile_version('SLEEP-STRENGTH')},
            span_ids=[sid], applicability={}, actor='Synthetic', rationale='This target is grounded in its own paragraph.',
            evidence_types=['measurement', 'comparison'], review=REVIEW, answer_bindings=[
                {key: deepcopy(spec[key]) for key in ('question', 'target_claim')} | {'relation': relation,
                 'answer_complete': True, 'target_coverage_complete': True, 'rationale': 'Exact separate locator.'}])
    receipt = sleep_strength_receipt(facts(), retrieved(library))
    rows = {r['relation']: r for r in receipt['statements']}
    assert {c['span_id'] for c in rows['supports']['citations']} == {spans[0]}
    assert {c['span_id'] for c in rows['refutes']['citations']} == {spans[1]}
    assert '第 1 页' in rows['supports']['statement'] and '第 2 页' not in rows['supports']['statement']
    assert '第 2 页' in rows['refutes']['statement'] and '第 1 页' not in rows['refutes']['statement']
    assert all('研究人群：成年人；暴露：急性对照条件；结局：上肢工作组表现' in r['statement'] for r in rows.values())
