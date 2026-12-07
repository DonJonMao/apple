"""Local training records, explicit load semantics and auditable lifecycle."""

from .anatomy import AnatomyReview
from .mapping_contract import (
    MAPPING_SCHEMA_VERSION,
    resolve_mapping_applicability,
    validate_candidate_mapping,
)
from .ontology import (
    DOMAIN_EVIDENCE_STATUSES,
    PARTICIPATION_ROLES,
    TARGET_SOURCES,
    infer_outcome_domain,
    muscle_target_registry,
    outcome_domain_registry,
    validate_outcome_selection,
)
from .schema import TRAINING_SCHEMA_VERSION, migrate_training
from .semantics import (
    LOAD_BASES,
    MEASUREMENT_MODES,
    TrainingError,
    condition_snapshot,
    load_change,
    load_semantics,
)
from .service import TrainingService

__all__ = [
    "TrainingService",
    "TrainingError",
    "migrate_training",
    "TRAINING_SCHEMA_VERSION",
    "LOAD_BASES",
    "MEASUREMENT_MODES",
    "condition_snapshot",
    "load_change",
    "load_semantics",
    "AnatomyReview",
    "MAPPING_SCHEMA_VERSION",
    "resolve_mapping_applicability",
    "validate_candidate_mapping",
    "DOMAIN_EVIDENCE_STATUSES",
    "PARTICIPATION_ROLES",
    "TARGET_SOURCES",
    "infer_outcome_domain",
    "muscle_target_registry",
    "outcome_domain_registry",
    "validate_outcome_selection",
]
