"""Public domain lookups keep all registry values and independently owned data."""
import pytest

from healthzip.training.ontology import outcome_domain, outcome_domain_registry
from healthzip.training.semantics import TrainingError


def test_every_domain_matches_the_complete_registry_and_is_independently_mutable():
    original = outcome_domain_registry()
    for expected in original["domains"]:
        identity = expected["domain_id"]
        first, second = outcome_domain(identity), outcome_domain(identity)
        assert first == second == expected and first is not second
        first["source_refs"].append("synthetic caller mutation")
        first["label_zh"] = "mutated label"
        assert second == expected and outcome_domain(identity) == expected
    assert outcome_domain_registry() == original


def test_mutating_a_complete_registry_does_not_change_single_domain_lookups():
    registry = outcome_domain_registry()
    expected = outcome_domain("maximal_strength")
    selected = next(row for row in registry["domains"] if row["domain_id"] == "maximal_strength")
    selected["source_refs"].clear()
    selected["numeric_advice_scope"] = None
    registry["domains"].clear()
    assert outcome_domain("maximal_strength") == expected


@pytest.mark.parametrize("identity", ["unknown-domain", None, ""])
def test_unknown_domain_lookup_keeps_explicit_refusal(identity):
    with pytest.raises(TrainingError, match="未知 Outcome Domain"):
        outcome_domain(identity)
