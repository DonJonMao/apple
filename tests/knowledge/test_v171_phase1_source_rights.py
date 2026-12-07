"""Exercise the current source, claim and rule gates on isolated records."""

import pytest

from healthzip.knowledge.acquisition import parse_jats
from healthzip.knowledge.core import POLICY
from healthzip.knowledge.rights import PARSER_VERSION
from healthzip.knowledge.store import dumps

SOURCE = "phase1-synthetic-rights"
CONTEXT = {"training_goal": "strength"}
REVIEW = {
    "reviewer": "Synthetic test fixture",
    "reviewer_kind": "synthetic_fixture",
    "reviewed_at": "2026-12-03T00:00:00+00:00",
    "rationale": "Software behavior with invented text",
    "content_checked": True,
    "application_checked": True,
}


def source_claim(kb, *, article_clear, locator):
    grant = "<license>CC BY 4.0</license>" if article_clear else ""
    raw = f"""<article><front><article-meta><permissions>{grant}</permissions>
    </article-meta></front><body>
    <p id="prose">Synthetic example.</p>
    <fig><caption><p id="figure-text">Synthetic figure text.</p></caption>
    <permissions><copyright-statement>All rights reserved.</copyright-statement>
    </permissions></fig></body></article>""".encode()
    kb.lib.seed(
        {
            "sources": [
                {
                    "source_id": SOURCE,
                    "title": "Synthetic rights fixture",
                    "canonical_url": "https://example.invalid/phase1-rights",
                    "corpus_roles": ["research"],
                }
            ]
        },
        {"cards": []},
    )
    metadata, spans, rights = parse_jats(raw)
    version = kb.lib.record_version(
        SOURCE, raw, "fulltext", {}, metadata, rights, "matched", spans, PARSER_VERSION
    )
    index = next(i for i, span in enumerate(spans) if span["locator"].get("native_id") == locator)
    span_id = f"{version}:s{index:05d}"
    return {
        "claim_id": "phase1-synthetic-claim",
        "version": "1",
        "statement": "Synthetic example statement",
        "scope": {"population": "synthetic"},
        "limitations": ["Synthetic data"],
        "evidence_links": [
            {"source_id": SOURCE, "source_version_id": version, "span_ids": [span_id]},
        ],
    }, span_id


@pytest.mark.parametrize(("article_clear", "locator"), [(False, "prose"), (True, "figure-text")])
def test_unresolved_document_or_component_cannot_authorize_claim(kb, article_clear, locator):
    claim, span_id = source_claim(kb, article_clear=article_clear, locator=locator)
    span = kb.lib.span(span_id)
    assert span["material_type"] == "fulltext" and span["identity_status"] == "matched"
    assert kb.lib.eligible(span, "fulltext") == (False, "rights_not_cleared")
    with pytest.raises(ValueError, match="rights_not_cleared"):
        kb.review_claim(claim, REVIEW)
    assert kb.core_status()["claims"] == []


def test_rule_activation_and_frozen_use_recheck_claim_span_rights(kb):
    claim, span_id = source_claim(kb, article_clear=True, locator="prose")
    assert kb.review_claim(claim, REVIEW)["status"] == "verified"
    rule = {
        "rule_id": "phase1-synthetic-rule",
        "rule_version": "1",
        "requested_capability": "plan_candidate",
        "capability_policy_version": POLICY["version"],
        "claim_refs": [{"claim_id": claim["claim_id"], "version": claim["version"]}],
        "conditions": [
            {"field": "training_goal", "op": "eq", "value": "strength", "origin": "user_plan"}
        ],
        "implementation_validation_refs": ["synthetic software fixture"],
        "application_logic": "Synthetic bounded plan",
        "limits": ["Synthetic example"],
        "exit_conditions": ["User stops"],
        "followup": "Record actual execution",
        "numeric_provenance": {"load": "equipment_constraint"},
        "permitted_actions": ["double_progression"],
    }
    assert kb.review_rule(rule, REVIEW)["status"] == "active"
    frozen = kb.release_core("phase1-synthetic-release")
    assert kb.reviewed_principles("progression", CONTEXT, frozen["release_id"])["principles"]

    with kb.lib.sources:
        kb.lib.sources.execute(
            "UPDATE span SET scope_rights_json=? WHERE span_id=?",
            (dumps({"status": "rights_pending", "index_allowed": False}), span_id),
        )

    with pytest.raises(ValueError, match="rights_not_cleared"):
        kb.review_rule({**rule, "rule_version": "2"}, REVIEW)
    for release in (None, frozen["release_id"]):
        result = kb.reviewed_principles("progression", CONTEXT, release)
        assert result["principles"] == []
        assert any(item["reason"] == "rights_not_cleared" for item in result["excluded"])
    assert (
        kb.lib.theories.execute(
            "SELECT sha256 FROM core_release WHERE release_id=?", (frozen["release_id"],)
        ).fetchone()[0]
        == frozen["sha256"]
    )
