"""Partial reviewed material stays readable without satisfying the whole method."""
import json

from streamlit.testing.v1 import AppTest

from healthzip.knowledge import domains
from healthzip.knowledge.product import explain_metric
from tests.knowledge.test_v15_retrieval import CONTEXT, REVIEW, add, result


def test_actual_product_and_page_keep_partial_definition_and_explicit_missing_method(kb, monkeypatch):
    _, sid = add(kb, identity='partial-method', bind=False)
    domains.link(kb, origin={'type': 'claim', 'id': 'partial-method', 'version': '1'}, relation='limits',
        target={'type': 'metric', 'id': 'STR-12', 'version': domains.profile_version('STR-12')}, span_ids=[sid],
        applicability={}, actor='Synthetic', rationale='Only scope is supported',
        evidence_types=['scope_limit'], review=REVIEW)
    item = explain_metric(kb, 'STR-12', 'strength', result(), CONTEXT, mode='lexical')
    assert item['evidence_context']['status'] == 'insufficient_evidence'
    assert item['evidence_context']['capability_permissions']['source_explanation'] is False
    assert item['evidence_context']['capability_permissions']['candidate'] is False
    part, = item['partial_source_explanations']
    assert part['source_feature_ids'] == [sid]
    assert '完整证据仍不足' in item['explanation']['summary']
    from healthzip.ui import health_explanation
    # The frozen product result reaches the actual ordinary reading component.
    monkeypatch.setattr(health_explanation, '_partial_answer_test', {'items': [item]}, raising=False)
    script = ('from healthzip.ui.health_explanation import _show_reviewed_result, _partial_answer_test\n'
              '_show_reviewed_result(_partial_answer_test)\n')
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    visible = '\n'.join(m.value for m in app.markdown)
    assert '可回答的来源部分' in visible and '完整证据仍不足' in visible
    assert 'Synthetic public evidence' in visible
    assert '个人变化的原因' in '\n'.join(c.value for c in app.caption)
    assert sid in json.dumps(item['partial_source_explanations'])
