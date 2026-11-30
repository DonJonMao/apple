"""Current rights govern excerpt display; scientific withdrawal preserves history."""
import json
from copy import deepcopy

import pytest

from healthzip.knowledge import KnowledgeWorkbench, topics
from healthzip.knowledge.frozen_reading import frozen_reading_projection
from tests.integration.test_followup_report_evidence import claim


@pytest.fixture
def kb(tmp_path):
    w = KnowledgeWorkbench(tmp_path / 'knowledge', environment_kind='synthetic_test')
    yield w
    w.close()


def frozen(kb):
    sid = claim(kb, 'sleep-synthetic', ['measurement'], topic='W6')
    evidence = topics.question_sources(kb, 'W6', include_evidence=True)
    assert evidence['evidence_spans'][0]['content']
    return sid, evidence


def test_rights_denial_hides_only_original_excerpt_and_keeps_frozen_value(kb):
    sid, evidence = frozen(kb)
    saved = deepcopy(evidence)
    with kb.lib.sources:
        kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
            (json.dumps({'index_allowed': False, 'status': 'reuse_withdrawn'}), 'sleep-synthetic'))
    result = frozen_reading_projection({'facts': {'reps': 10}, 'evidence': evidence}, root=kb.lib.root)
    excerpt = result['value']['evidence']['evidence_spans'][0]
    assert 'content' not in excerpt and excerpt['span_id'] == sid
    assert result['raw_content_allowed'] is False
    assert result['blocked_spans'][0]['reason'] == 'rights_not_cleared'
    assert result['value']['facts'] == {'reps': 10}
    assert result['value']['evidence']['items'] == evidence['items']
    assert evidence == saved


def test_scientific_withdrawal_does_not_revoke_historical_display_rights(kb):
    _, evidence = frozen(kb)
    kb.lib.update_state('sleep-synthetic', 'withdrawn', 'Synthetic scientific correction')
    result = frozen_reading_projection(evidence, root=kb.lib.root)
    assert result['raw_content_allowed'] is True
    assert result['value'] == evidence and result['value'] is not evidence


def test_component_rights_and_usage_scope_checked_separately(kb):
    sid, evidence = frozen(kb)
    with kb.lib.sources:
        kb.lib.sources.execute('UPDATE span SET scope_rights_json=? WHERE span_id=?',
            (json.dumps({'index_allowed': True, 'license_id': 'CC-BY-NC-ND'}), sid))
    assert frozen_reading_projection(evidence, root=kb.lib.root)['raw_content_allowed'] is True
    restricted = frozen_reading_projection(evidence, root=kb.lib.root, usage_scope='commercial')
    assert restricted['raw_content_allowed'] is False
    assert restricted['blocked_spans'][0]['reason'] == 'noncommercial_scope_required'


def test_missing_current_library_withholds_source_prose_but_facts_stay_readable(kb, tmp_path):
    _, evidence = frozen(kb)
    missing = tmp_path / 'missing'
    result = frozen_reading_projection({'facts': {'sleep_minutes': 455}, 'evidence': evidence}, root=missing)
    assert result['raw_content_allowed'] is False
    assert result['value']['facts']['sleep_minutes'] == 455
    assert not missing.exists()


def test_reading_resolves_only_evidence_references_and_audit_scans_inline_objects(kb):
    _, evidence = frozen(kb)
    source_span = evidence['evidence_spans'][0]
    calls = []
    def resolve(ref):
        calls.append(ref)
        return source_span
    referenced = {'fact_reference': {'$frozen_object': 'personal-fact'},
                  'evidence_spans': [{'$frozen_object': 'original-source'}]}
    result = frozen_reading_projection(referenced, root=kb.lib.root, resolve_span=resolve)
    assert calls == [{'$frozen_object': 'original-source'}]
    assert result['value']['fact_reference'] == {'$frozen_object': 'personal-fact'}
    assert result['value']['evidence_spans'][0] == source_span
    with kb.lib.sources:
        kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
            (json.dumps({'index_allowed': False}), 'sleep-synthetic'))
    bundle = {'content_objects': {'source-object': source_span}, 'analysis_objects': {'a': {'reps': 10}}}
    projected = frozen_reading_projection(bundle, root=kb.lib.root)
    assert projected['raw_content_allowed'] is False
    assert 'content' not in projected['value']['content_objects']['source-object']
    assert bundle['content_objects']['source-object']['content'] == source_span['content']


def test_current_rights_rechecked_for_same_cached_frozen_bytes(kb):
    _, evidence = frozen(kb)
    assert frozen_reading_projection(evidence, root=kb.lib.root)['raw_content_allowed'] is True
    with kb.lib.sources:
        kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
            (json.dumps({'index_allowed': True, 'display_allowed': False}), 'sleep-synthetic'))
    result = frozen_reading_projection(evidence, root=kb.lib.root)
    assert result['raw_content_allowed'] is False
    assert result['blocked_spans'][0]['reason'] == 'source_display_not_permitted'


def test_real_frozen_audit_allows_legal_refs_and_withholds_after_rights_change(kb, tmp_path, monkeypatch):
    from contextlib import closing

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report
    from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
    from tests.integration.test_report_repair_contract import CUTOFF, independent_records

    original = KnowledgeWorkbench
    monkeypatch.setattr('healthzip.knowledge.KnowledgeWorkbench', lambda *a, **kw:
                        original(*a, **{**kw, 'environment_kind': 'synthetic_test'}))
    claim(kb, 'method', ['measurement', 'comparison'], topic='W4')
    with closing(Repository(tmp_path / 'synthetic.sqlite3')) as repo:
        independent_records(repo)
        report = create_report(repo, {'cutoff_time': CUTOFF, 'timezone': 'Asia/Shanghai'},
                               period='week', knowledge_root=kb.lib.root, include_details=True)
        bundle = audit_bundle(repo, report['report_id'])
        before = json.dumps(bundle, ensure_ascii=False, sort_keys=True)
        permitted = frozen_reading_projection(bundle, root=kb.lib.root)
        assert permitted['raw_content_allowed'] is True and permitted['checked_span_count'] > 0
        with kb.lib.sources:
            kb.lib.sources.execute('UPDATE version SET rights_json=? WHERE source_id=?',
                (json.dumps({'index_allowed': False}), 'method'))
        denied = frozen_reading_projection(bundle, root=kb.lib.root)
        assert denied['raw_content_allowed'] is False
        assert json.dumps(bundle, ensure_ascii=False, sort_keys=True) == before
        assert reconstruct_report(bundle) == report
