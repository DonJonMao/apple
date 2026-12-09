"""Authorization and applicability checks for precise model-source purposes."""

from contextlib import closing

import pytest

from healthzip.knowledge import KnowledgeWorkbench
from healthzip.knowledge.muscle_judgment import (
    muscle_judgment_evidence_current,
    read_muscle_judgment_span,
    retrieve_muscle_judgment,
    set_muscle_judgment_permission,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, RIGHTS, authorize, register_method

CUTOFF = "2090-01-01T00:00:00+00:00"


@pytest.fixture
def library(tmp_path):
    with closing(KnowledgeWorkbench(tmp_path, environment_kind="synthetic_test")) as opened:
        yield opened


def _retrieve(library, *, topics=("specificity", "order"), cutoff=CUTOFF, endpoint=ENDPOINT,
              outcomes=("fixed_load_repetitions",), context=None, budget=10000):
    return retrieve_muscle_judgment(library, questions=topics, outcomes=outcomes, cutoff_time=cutoff,
                                   endpoint=endpoint, commercial=True, context=context, budget=budget)


def _revoke(library, span):
    set_muscle_judgment_permission(library, span, endpoint=ENDPOINT, reviewer="test authority",
                                   rationale="withdraw synthetic scope", model_input=False, commercial=True)


def _add(library, label, topic, **kwargs):
    reference = register_method(library, label, topic, **kwargs)
    authorize(library, reference)
    return reference


def test_authorized_exact_sources_and_current_display_are_separate(library):
    core = _add(library, "comparison", "specificity")
    order = register_method(library, "order", "order", role="limit")
    authorize(library, order, display=False, export=True)
    expected = _retrieve(library)
    assert expected["status"] == "ready" and expected["independent_research_count"] == 2
    assert [row["span_id"] for row in expected["sources"]] == [core, order]
    second = expected["sources"][1]
    assert second["text"].startswith("Synthetic test passage order") and second["export_allowed"]
    assert read_muscle_judgment_span(library, second, purpose="display")["status"] == "withheld"
    assert read_muscle_judgment_span(library, second, purpose="export")["text"] is None
    assert not _retrieve(library, endpoint="https://other.invalid/v1/chat/completions")["sources"]
    _revoke(library, order)
    assert not muscle_judgment_evidence_current(library, expected["sources"], cutoff_time=CUTOFF,
                                               endpoint=ENDPOINT, commercial=True)
    assert read_muscle_judgment_span(library, second, purpose="export")["status"] == "withheld"
    fresh = authorize(library, order, display=True)
    assert fresh["grant_id"] != second["grant_id"]
    assert not muscle_judgment_evidence_current(library, expected["sources"], cutoff_time=CUTOFF,
                                               endpoint=ENDPOINT, commercial=True)
    assert read_muscle_judgment_span(library, second)["text"] == second["text"]
    assert read_muscle_judgment_span(library, {**second, "text_hash": "incorrect"})["status"] == "withheld"


def test_ranked_sources_do_not_double_count_the_same_research(library):
    core = _add(library, "comparison", "specificity")
    _add(library, "version-a", "order", study_id="shared-trial", role="support")
    _add(library, "version-b", "order", study_id="shared-trial", role="limit")
    counter = _add(library, "contrary", "order", role="counter")
    result = _retrieve(library)
    assert result["status"] == "ready" and result["independent_research_count"] == 3
    assert core in {row["span_id"] for row in result["sources"]}
    assert counter in {row["span_id"] for row in result["sources"]}
    assert sum(row["study_id"] == "shared-trial" for row in result["sources"]) == 1
    assert "same_study_other_version" in {row["reason"] for row in result["excluded"]}


def test_task_context_and_pubmed_abstract_are_not_scope_authority(library):
    _add(library, "comparison", "specificity")
    one_rm = _add(library, "one-rm", "reliability", claim_id="V15-CLAIM-MEASURED-ONE-RM-RELIABILITY-SCOPE")
    repetition = _add(library, "repetition", "reliability", role="limit")
    _add(library, "other-domain-same-topic", "order", outcome="hypertrophy")
    _add(library, "acute-only", "sleep", requirements=("paired_sleep",), role="limit")
    effort = _add(library, "effort", "effort", requirements=("direct_rir",), role="limit")
    abstract = register_method(library, "one-rm-abstract", "reliability", material="abstract")
    with pytest.raises(ValueError, match="insufficient_material_depth"):
        authorize(library, abstract)
    result = _retrieve(library, topics=("effort", "reliability", "order", "sleep"), context={"direct_rir": True})
    assert {row["span_id"] for row in result["sources"]}.issuperset({repetition, effort})
    assert one_rm not in {row["span_id"] for row in result["sources"]}
    assert {row["topic"] for row in result["excluded"] if row["reason"] == "task_outcome_or_measurement_scope_mismatch"} == {
        "order", "sleep", "reliability"}
    sleep = _retrieve(library, topics=("sleep",), context={"paired_sleep": True})
    assert {row["topic"] for row in sleep["sources"]} == {"specificity", "sleep"}


def test_licenses_missing_chapters_and_unavailable_receipt(library):
    core = _add(library, "comparison", "specificity")
    noncommercial = register_method(library, "no-commercial", "order", rights={**RIGHTS, "license_id": "CC-BY-NC"})
    with pytest.raises(ValueError, match="source_usage_scope_not_cleared"):
        authorize(library, noncommercial)
    abstract = register_method(library, "false-fulltext", "order", section="Article / Abstract")
    with pytest.raises(ValueError, match="not_original_body_passage"):
        authorize(library, abstract)
    placeholder = register_method(library, "unwritten-chapter", "order", structured={"unwritten": True})
    with pytest.raises(ValueError, match="passage_requires_complete_reviewed_context"):
        authorize(library, placeholder)
    _add(library, "planned-follow-up", "order")
    retired = _retrieve(library)
    library.core_state("claim", "SYNTHETIC-METHOD-planned-follow-up", "1", "revoked",
                       actor="synthetic authority", rationale="withdraw review")
    assert read_muscle_judgment_span(library, retired["sources"][1])["status"] == "withheld"
    result = _retrieve(library)
    assert result["status"] == "unavailable" and [row["span_id"] for row in result["sources"]] == [core]
    assert not _retrieve(library, cutoff="2000-01-01T00:00:00+00:00")["sources"]
    no_capacity = _retrieve(library, budget=10)
    assert not no_capacity["sources"] and "complete_passage_group_exceeds_budget" in {x["reason"] for x in no_capacity["excluded"]}
