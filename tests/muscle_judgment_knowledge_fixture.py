"""Synthetic authority fixture with real production registry writes."""

from healthzip.knowledge import KnowledgeWorkbench
from healthzip.knowledge.muscle_judgment import set_muscle_judgment_permission
from healthzip.knowledge.store import now

ENDPOINT = "https://controlled.invalid/v1/chat/completions"
RIGHTS = {"license_id": "CC0", "scope_policy_version": "synthetic-component-scope-1",
          "index_allowed": True, "redistribution_allowed": True, "derivative_redistribution_allowed": True}


def register_method(workbench, label, topic, *, role="support", outcome="fixed_load_repetitions",
                    material="fulltext", rights=None, study_id=None, claim_id=None, section="Synthetic discussion",
                    requirements=(), structured=None):
    sid = "SYNTHETIC-METHOD-" + label
    manifest = {"source_id": sid, "title": "Synthetic method fixture " + label,
                "canonical_url": "https://synthetic.invalid/method/" + label}
    if study_id:
        manifest["study_identity"] = study_id
    workbench.lib.seed({"sources": [manifest]}, {"cards": []})
    passage = ("Synthetic test passage " + label + ". Compare repetitions only under the declared and recorded "
               "conditions. Keep the observed range and repeat with the same equipment and effort.")
    version = workbench.lib.record_version(sid, passage.encode(), material, {"fixture": True},
        manifest, RIGHTS if rights is None else rights, "matched",
        [{"text": passage, "section_path": section, "locator": {"page": 3}, "structured": structured or {}}])
    span_id = version + ":s00000"
    if material == "fulltext":
        workbench.review_claim(
            {"claim_id": claim_id or sid, "version": "1", "statement": "Synthetic method justification fixture.",
             "scope": {"muscle_judgment": [{"topic": topic, "role": role,
                                            "outcomes": [outcome], "span_ids": [span_id],
                                            "requirements": list(requirements)}]},
             "limitations": ["Applies to a synthetic method check."],
             "evidence_links": [{"source_id": sid, "source_version_id": version, "span_ids": [span_id]}]},
            {"reviewer_kind": "synthetic_fixture", "reviewer": "isolated software test",
             "reviewed_at": now(), "rationale": "method and refusal-path fixture", "content_checked": True},
        )
    return span_id


def authorize(workbench, span_id, endpoint=ENDPOINT, *, display=True, export=True):
    return set_muscle_judgment_permission(workbench, span_id, endpoint=endpoint, reviewer="synthetic authority test",
        rationale="CC0 fixture", display=display, export=export, commercial=True)


def seed_muscle_judgment_knowledge(root, *, endpoint=ENDPOINT, display=True, export=True):
    workbench = KnowledgeWorkbench(root, environment_kind="synthetic_test")
    try:
        references = {
            name: register_method(workbench, name, topic, role=role)
            for name, topic, role in (("comparison", "specificity", "support"), ("order", "order", "limit"),
                                      ("effort", "effort", "limit"), ("retest", "reliability", "limit"))
        }
        for span_id in references.values():
            authorize(workbench, span_id, endpoint, display=display, export=export)
        return references
    finally:
        workbench.close()
