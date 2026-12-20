"""Phase 1 contracts through the real training ledger and frozen report readers."""

import csv
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier

import jsonschema
import pytest

from healthzip.analytics.v13 import analyze
from healthzip.db.repository import Repository
from healthzip.knowledge.store import Libraries
from healthzip.training import AnatomyReview, TrainingService, resolve_mapping_applicability
from healthzip.training.anatomy import assert_mapping_version, freeze_mapping
from healthzip.training.exchange import export_training, import_training
from healthzip.training.mapping_contract import validate_candidate_mapping
from healthzip.training.ontology import muscle_target_registry
from healthzip.training.semantics import TrainingError, timestamp
from healthzip.workflows.period_report import create_report, load_report

EXERCISE = "psa.ex.barbell_bench_press"
ARTIFACTS = Path(__file__).resolve().parents[2] / "artifacts" / "v171_phase1"
CONDITION = {
    "equipment_type": "barbell",
    "rom_protocol": "synthetic_full",
    "settings_confirmed": True,
    "settings": {"bench_angle": 0, "grip_width": "synthetic_standard", "grip_orientation": "overhand"},
}


def candidate(**changes):
    return {
        "mapping_id": "synthetic.bench.pectoralis",
        "mapping_version": "1",
        "exercise_id": EXERCISE,
        "exercise_definition_version": 1,
        "target_id": "muscle.pectoralis_major",
        "participation_role": "direct",
        "applicability_conditions": {
            "equipment": "barbell", "bench_angle": 0, "grip_width": "synthetic_standard",
            "grip_orientation": "overhand", "rom": "synthetic_full",
        },
        "evidence_refs": [],
        "evidence_type": "anatomy",
        "rights_status": "unresolved",
        "review_status": "proposed",
        "reviewer_id": None,
        "reviewed_at": None,
        "effective_from": None,
        "effective_to": None,
        "available_at": None,
        **changes,
    }


@pytest.fixture
def local(tmp_path):
    repo = Repository(tmp_path / "training.sqlite3")
    svc = TrainingService(repo)
    try:
        yield repo, svc, AnatomyReview(svc)
    finally:
        repo.close()


@pytest.fixture
def evidence(tmp_path):
    lib = Libraries(tmp_path / "knowledge")
    source_id = "phase1-synthetic-mapping-source"
    lib.seed({"sources": [{
        "source_id": source_id, "title": "Synthetic anatomy",
        "canonical_url": "https://example.invalid/phase1",
    }]}, {"cards": []})

    def references(*, clear=True, component_rights=None, license_id="CC-BY-4.0"):
        contents = json.dumps([clear, component_rights, license_id]).encode()
        version_id = lib.record_version(
            source_id, contents, "fulltext", {}, {},
            {"index_allowed": clear, "license_id": license_id if clear else None},
            "matched", [{"text": "Synthetic anatomy span.", "locator": {"paragraph": 1},
                         "rights": component_rights or {}}],
        )
        return [{
            "source_id": source_id, "version_id": version_id, "span_id": version_id + ":s00000",
            "locator": "Synthetic paragraph 1",
        }]

    try:
        yield lib, references
    finally:
        lib.close()


def approve(governance, mapping, evidence, **changes):
    library, refs = evidence
    now = timestamp()
    arguments = {
        "base_revision": 1, "reviewer_id": "synthetic test reviewer",
        "reviewed_at": now, "decision": "approved", "rights_status": "approved_for_product",
        "effective_from": now, "evidence_refs": refs(), "source_library": library,
        **changes,
    }
    return governance.review(mapping, **arguments)


def observation_condition(svc):
    equipment = svc.create_equipment("Synthetic bar", "barbell")
    return {
        **CONDITION, "equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
        "load_basis_confirmed": True, "side": "both", "repetition_semantics": "simultaneous",
    }


def test_real_catalog_navigation_tags_and_proposals_do_not_bind(local):
    repo, svc, _ = local
    catalog = svc.search_exercises()
    assert len(catalog) == 46
    assert sum(len(item["muscle_participation_proposals"]) for item in catalog) == 93
    assert all(not item.get("reviewed_anatomy") for item in catalog)
    exercise = svc.get_exercise(EXERCISE)
    session = svc.start_session("Synthetic navigation")
    instance = svc.add_exercise(session["id"], EXERCISE, {
        **observation_condition(svc),
        "display_regions": exercise["display_regions"],
        "upstream_muscle_tags": {"use": "navigation", "primary": ["muscle.pectoralis_major"]},
        "muscle_participation_proposals": exercise["muscle_participation_proposals"],
    })
    svc.add_set(instance["id"], {"completion_state": "completed", "reps": 5})
    assert instance["reviewed_anatomy_snapshot"] is None
    metrics = analyze(repo, use_cache=False)["metrics"]
    assert all(metrics[key]["value"] is None for key in ("STR-05", "STR-06"))


def test_schema_registry_and_candidate_dossiers():
    schema = json.loads((ARTIFACTS / "mapping_contract.schema.json").read_bytes())
    validator = jsonschema.Draft202012Validator(schema)
    validator.check_schema(schema)
    entities = muscle_target_registry()["entities"]
    ids = {row["target_id"]: row for row in entities}
    assert len(ids) == len(entities)
    assert "chest" not in ids and "back" not in ids
    assert ids["muscle.pectoralis_major.clavicular_portion"]["parent_id"] == "muscle.pectoralis_major"
    assert all(ids[row["parent_id"]]["kind"] == "muscle" for row in entities if row["kind"] == "portion")
    with (ARTIFACTS / "candidate_mapping_dossiers.csv").open(encoding="utf-8-sig", newline="") as file:
        dossiers = list(csv.DictReader(file))
    assert len(dossiers) == 52 and len({row["exercise_id"] for row in dossiers}) == 19
    for row in dossiers:
        record = {key: row[key] or None for key in schema["required"]}
        record["exercise_definition_version"] = int(record["exercise_definition_version"])
        record.update(applicability_conditions=json.loads(record["applicability_conditions"]),
                      evidence_refs=json.loads(record["evidence_refs"] or "[]"))
        validator.validate(record)
        validate_candidate_mapping(record, row["exercise_id"], record["exercise_definition_version"])
        assert row["review_status"] == "unreviewed" and row["quantitative_count_allowed"] == "no"
    with (ARTIFACTS / "rights_aware_evidence_matrix.csv").open(encoding="utf-8-sig", newline="") as file:
        sources = {row["source_id"]: row for row in csv.DictReader(file)}
    assert sources["M11"]["doi_or_local_identity"] == "10.1007/s40279-025-02344-w"
    assert sources["M12"]["doi_or_local_identity"] == "10.1007/s40279-024-02006-3"


def test_freeze_rejects_unreviewed_input_and_condition_injection(local):
    _, svc, governance = local
    mapping = candidate()
    governance.propose(mapping)
    condition = observation_condition(svc)
    session = svc.start_session("Synthetic candidate")
    with pytest.raises(TrainingError, match="mapping_not_approved"):
        svc.add_exercise(session["id"], EXERCISE, condition, reviewed_anatomy_snapshot=mapping)
    assert not svc.get_session(session["id"])["exercises"]
    instance = svc.add_exercise(session["id"], EXERCISE, condition)
    with pytest.raises(TrainingError, match="不能采用"):
        svc.update_condition(instance["id"], {**condition, "reviewed_anatomy_snapshot": mapping},
                             base_revision=instance["revision"])


@pytest.mark.parametrize("key", ["mapping_version", "reviewer_id", "evidence_refs", "review_event_id"])
def test_freeze_requires_version_reviewer_and_evidence(local, evidence, key):
    _, _, governance = local
    governance.propose(candidate())
    approved = approve(governance, candidate(), evidence)["mapping"]
    approved.pop(key)
    with pytest.raises(TrainingError, match=key):
        freeze_mapping(approved, EXERCISE, 1, timestamp(), condition=CONDITION)


@pytest.mark.parametrize(("field", "value"), [
    ("equipment_type", "dumbbell"), ("rom_protocol", "synthetic_partial"),
    ("settings", {"bench_angle": 30, "grip_width": "synthetic_standard", "grip_orientation": "overhand"}),
    ("settings", {"bench_angle": 0, "grip_width": "wide", "grip_orientation": "overhand"}),
])
def test_applicability_blocks_mismatched_or_missing_conditions(local, evidence, field, value):
    _, _, governance = local
    governance.propose(candidate())
    mapping = approve(governance, candidate(), evidence)["mapping"]
    condition = {**CONDITION, field: value}
    assert resolve_mapping_applicability(mapping, condition)["status"] == "unknown"
    with pytest.raises(TrainingError, match="mapping_condition_mismatch"):
        freeze_mapping(mapping, EXERCISE, 1, timestamp(), condition=condition)
    assert resolve_mapping_applicability(mapping, {})["status"] == "unresolved"
    assert resolve_mapping_applicability(
        mapping, {**CONDITION, "settings_confirmed": False},
    )["status"] == "unresolved"
    with pytest.raises(TrainingError, match="mapping_condition_missing"):
        freeze_mapping(mapping, EXERCISE, 1, timestamp(), condition={})
    with pytest.raises(TrainingError, match="定义版本"):
        freeze_mapping(mapping, EXERCISE, 2, timestamp(), condition=CONDITION)


def test_applicability_blocks_conflicting_aliases_and_ambiguous_laterality():
    assert resolve_mapping_applicability(
        candidate(), {**CONDITION, "bench_angle": 30},
    )["status"] == "unresolved"
    mapping = candidate(applicability_conditions={"laterality": "bilateral"})
    assert resolve_mapping_applicability(mapping, {"side": "both"})["status"] == "unresolved"
    simultaneous = {"side": "both", "repetition_semantics": "simultaneous"}
    assert resolve_mapping_applicability(mapping, simultaneous)["status"] == "applicable"
    assert resolve_mapping_applicability(
        mapping, {**simultaneous, "laterality": "unilateral"},
    )["status"] == "unresolved"
    assert resolve_mapping_applicability(mapping, {"side": "right"})["status"] == "unknown"


def test_review_denies_unresolved_rights_and_emg_only(local, evidence):
    _, _, governance = local
    library, refs = evidence
    mapping = candidate()
    governance.propose(mapping)
    with pytest.raises(TrainingError, match="rights_not_cleared"):
        approve(governance, mapping, evidence, evidence_refs=refs(clear=False))
    with pytest.raises(TrainingError, match="rights_not_cleared"):
        approve(governance, mapping, evidence, evidence_refs=refs(component_rights={
            "index_allowed": False, "status": "rights_pending",
        }))
    with pytest.raises(TrainingError, match="noncommercial_scope_required"):
        approve(governance, mapping, evidence, usage_scope="commercial",
                evidence_refs=refs(license_id="CC-BY-NC-4.0"))
    assert governance.get(mapping)["revision"] == 1
    emg = candidate(mapping_id="synthetic.emg", evidence_type="emg_context")
    governance.propose(emg)
    with pytest.raises(TrainingError, match="证据类型"):
        approve(governance, emg, (library, refs))


def test_expired_or_not_yet_visible_mapping_cannot_freeze(local, evidence):
    _, _, governance = local
    governance.propose(candidate())
    expiration = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    mapping = approve(governance, candidate(), evidence, effective_to=expiration)["mapping"]
    with pytest.raises(TrainingError, match="已过期"):
        freeze_mapping(mapping, EXERCISE, 1, expiration, condition=CONDITION)
    too_early = (datetime.fromisoformat(mapping["available_at"]) - timedelta(microseconds=1)).isoformat()
    with pytest.raises(TrainingError, match="生效或可见"):
        freeze_mapping(mapping, EXERCISE, 1, too_early, condition=CONDITION)


def test_local_review_event_authorizes_only_its_frozen_version(local, evidence):
    repo, svc, governance = local
    mapping = candidate()
    governance.propose(mapping)
    approved = approve(governance, mapping, evidence)
    snapshot = freeze_mapping(approved["mapping"], EXERCISE, 1, timestamp(), condition=CONDITION)
    assert snapshot["review_event_id"] == approved["event_id"]
    schema = json.loads((ARTIFACTS / "mapping_contract.schema.json").read_bytes())
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    validator.validate(snapshot)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate({**snapshot, "evidence_type": "emg_context"})
    with pytest.raises(TrainingError, match="已登记"):
        assert_mapping_version(repo.conn, svc.user_id, {**snapshot, "reviewer_id": "other"})

    other = TrainingService(repo, user_id="synthetic other user")
    other_condition = observation_condition(other)
    session = other.start_session("Synthetic different user")
    with pytest.raises(TrainingError, match="mapping_not_approved"):
        other.add_exercise(session["id"], EXERCISE, other_condition, reviewed_anatomy_snapshot=snapshot)


def test_pre_review_phase1_snapshot_can_be_preserved_but_not_reapplied(local):
    _, svc, _ = local
    now = timestamp()
    snapshot = candidate(
        mapping_schema_version="exercise-muscle-participation-1.0.0",
        target_id="muscle.rhomboids", version="1", definition_version=1,
        review_status="approved", rights_status="approved_for_product",
        reviewer_id="synthetic old reviewer", reviewed_at=now, effective_from=now,
        frozen_at=now, evidence_refs=["synthetic earlier source"], applicability_status=True,
    )
    snapshot.pop("available_at")
    preserved = freeze_mapping(snapshot, EXERCISE, 1, now, preserve_time=True, condition=CONDITION)
    assert preserved == snapshot
    session = svc.start_session("Synthetic old Phase 1 snapshot")
    with pytest.raises(TrainingError, match="mapping_not_approved"):
        svc.add_exercise(session["id"], EXERCISE, observation_condition(svc),
                         reviewed_anatomy_snapshot=snapshot)


def test_two_reviewers_cannot_apply_the_same_revision(local, evidence):
    repo, _, governance = local
    library, references = evidence
    mapping = candidate()
    governance.propose(mapping)
    refs = references()
    gate = Barrier(2)

    def review(reviewer):
        connection = Repository(repo.path)
        try:
            sources = Libraries(library.root)
            try:
                gate.wait(timeout=10)
                return AnatomyReview(TrainingService(connection)).review(
                    mapping, base_revision=1, reviewer_id=reviewer, reviewed_at=timestamp(),
                    decision="approved", rights_status="approved_for_product", effective_from=timestamp(),
                    evidence_refs=refs, source_library=sources,
                )
            finally:
                sources.close()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(review, ["synthetic reviewer A", "synthetic reviewer B"]))
    assert sorted(result["status"] for result in results) == ["conflicted", "saved"]
    assert governance.get(mapping)["revision"] == 2


def test_persisted_revocation_and_concurrent_revision_keep_frozen_report(local, evidence, tmp_path):
    repo, svc, governance = local
    mapping = candidate()
    recorded = governance.propose(mapping, event_id="phase1-propose-once")
    proposed = datetime.now(timezone.utc).isoformat()
    assert governance.propose(mapping, event_id="phase1-propose-once")["replayed"]
    approval = approve(governance, mapping, evidence)
    assert approval["revision"] == 2
    assert governance.get(mapping, cutoff_time=recorded["mapping"]["available_at"]) is None
    assert governance.get(mapping, cutoff_time=proposed)["revision"] == 1
    condition = observation_condition(svc)
    session = svc.start_session("Synthetic frozen mapping")
    instance = svc.add_exercise(session["id"], EXERCISE, condition, reviewed_anatomy_snapshot=mapping)
    frozen = instance["reviewed_anatomy_snapshot"]
    actual = svc.add_set(instance["id"], {"completion_state": "completed", "reps": 8})
    report = create_report(repo, analyze(repo, use_cache=False), period="week",
                           knowledge_root=tmp_path / "no-knowledge", include_details=True)
    template = svc.save_session_as_template(session["id"], "Synthetic frozen plan")
    other = Repository(repo.path)
    try:
        actor = AnatomyReview(TrainingService(other))
        assert actor.revoke(mapping, base_revision=1, reviewer_id="synthetic",
                            reason="stale decision")["status"] == "conflicted"
        revoked = actor.revoke(mapping, base_revision=2, reviewer_id="synthetic",
                               reason="synthetic scope changed")
        assert revoked["revision"] == 3
    finally:
        other.close()
    assert governance.get(mapping)["mapping"]["review_status"] == "revoked"
    assert governance.get(mapping)["mapping"]["available_at"] == revoked["revocation"]["available_at"]
    assert governance.get(mapping, cutoff_time=frozen["frozen_at"])["mapping"]["review_status"] == "approved"
    with pytest.raises(TrainingError, match="mapping_not_approved"):
        svc.add_exercise(session["id"], EXERCISE, condition, reviewed_anatomy_snapshot=frozen)
    reused = svc.start_session(template_id=template["id"])
    assert reused["exercises"][0]["reviewed_anatomy_snapshot"] is None
    assert svc.get_set(actual["id"])["reviewed_anatomy_snapshot"] == frozen
    stored = load_report(repo, report["report_id"], include_details=True)
    row = next(row for row in stored["multi_period"]["raw_training_records"]
               if row["set_uuid"] == actual["set_uuid"])
    assert row["reviewed_anatomy_snapshot"] == frozen
    for fmt in ("json", "csv"):
        exported = export_training(repo, tmp_path / f"training.{fmt}", session_ids=[session["id"]])
        restored = Repository(tmp_path / f"restored-{fmt}.sqlite3")
        try:
            result = import_training(restored, exported)
            assert result["new"] == 1 and result["invalid"] == 0, result
            restored_svc = TrainingService(restored)
            restored_set = restored_svc.get_set(actual["set_uuid"])
            assert restored_set["reviewed_anatomy_snapshot"] == frozen
            assert restored_set["available_at"] >= actual["available_at"]
            another_session = restored_svc.start_session("Synthetic new session")
            with pytest.raises(TrainingError, match="mapping_not_approved"):
                restored_svc.add_exercise(another_session["id"], EXERCISE, condition,
                                          reviewed_anatomy_snapshot=frozen)
        finally:
            restored.close()


def test_context_only_never_activates_exposure_and_actual_set_total_stays_one(local, evidence):
    repo, svc, governance = local
    mapping = candidate(participation_role="context_only", evidence_type="emg_context")
    governance.propose(mapping)
    approve(governance, mapping, evidence)
    indirect = candidate(mapping_id="synthetic.bench.triceps", target_id="muscle.triceps_brachii",
                         participation_role="indirect")
    governance.propose(indirect)
    approve(governance, indirect, evidence)
    session = svc.start_session("Synthetic context only")
    item = svc.add_exercise(session["id"], EXERCISE, observation_condition(svc),
                            reviewed_anatomy_snapshot={"participations": [mapping, indirect]})
    snapshot = item["reviewed_anatomy_snapshot"]
    assert len(snapshot["participations"]) == 2
    assert {row["frozen_at"] for row in snapshot["participations"]} == {snapshot["frozen_at"]}
    svc.add_set(item["id"], {"completion_state": "completed", "reps": 8})
    metrics = analyze(repo, use_cache=False)["metrics"]
    assert all(metrics[key]["value"] is None for key in ("STR-05", "STR-06"))
    assert metrics["STR-02"]["valid_n"] == 1


def test_imported_catalog_definition_cannot_publish_anatomy_assertions(local, tmp_path):
    repo, svc, _ = local
    definition = {
        **svc.get_exercise(EXERCISE),
        "exercise_id": "custom.synthetic-imported-anatomy",
        "reviewed_anatomy": candidate(review_status="approved"),
    }
    source = tmp_path / "custom-catalog.json"
    source.write_text(json.dumps({
        "schema_version": "1.3.0",
        "format": "healthzip.training.bundle",
        "exercise_definitions": [definition],
        "sessions": [],
    }))
    assert import_training(repo, source)["invalid"] == 0
    assert svc.get_exercise(definition["exercise_id"])["reviewed_anatomy"] is None
