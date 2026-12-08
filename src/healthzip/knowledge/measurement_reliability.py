"""Reviewed repeatability contracts for fixed training outcome series."""

import json

from .authority_time import _core_receipt, _source_visibility, _visible

VERSION = "training-measurement-reliability-1"
IDENTITY_FIELDS = ("task_id", "outcome_series_id", "measurement_mode", "outcome_unit", "protocol")


def reviewed_contract(claim, review):
    """Recognize the optional, explicitly reviewed numeric SourceClaim scope."""
    scope = claim.get("scope")
    contract = scope.get("measurement_reliability") if isinstance(scope, dict) else None
    if contract is None:
        return None
    if not isinstance(contract, dict) or contract.get("contract_version") != VERSION:
        raise ValueError("unknown training measurement reliability contract")
    error = contract.get("measurement_error")
    design = contract.get("trend_design")
    if (claim.get("numeric") is not True or review.get("measurement_reliability_checked") is not True
            or not isinstance(error, dict) or error.get("design") != "matched_external"
            or not all(isinstance(error.get(key), str) and error[key] for key in IDENTITY_FIELDS[:-1])
            or not isinstance(error.get("protocol"), dict) or not error["protocol"]
            or not all(isinstance(field, dict) for field in (design, contract.get("practical_equivalence")))):
        raise ValueError("training reliability requires reviewed numeric evidence and an exact outcome protocol")
    return contract


def available_contracts(library, cutoff):
    """Read only current, dated SourceClaims available at this report cutoff."""
    if not library.theories.execute("SELECT 1 FROM sqlite_master WHERE name='source_claim'").fetchone():
        return {}
    rows = library.theories.execute(
        "SELECT * FROM source_claim WHERE status='verified' "
        "AND json_extract(payload_json, '$.scope.measurement_reliability.contract_version')=?", (VERSION,),
    )
    contracts = {}
    for row in rows:
        claim, review = json.loads(row["payload_json"]), json.loads(row["review_json"])
        if review.get("reviewer_kind") == "synthetic_fixture" or not _visible(review.get("reviewed_at"), cutoff):
            continue
        contract = reviewed_contract(claim, review)
        receipt = _core_receipt(library, "claim", row["claim_id"], row["version"], cutoff, ())
        if not receipt:
            continue
        refs = [{"source_id": link["source_id"], "source_version_id": link["source_version_id"], "span_id": span_id}
                for link in claim["evidence_links"] for span_id in link["span_ids"]]
        if not refs or not all(_source_visibility(library, ref, cutoff) for ref in refs):
            continue
        evidence_refs = [{"source_id": ref["source_id"], "version_id": ref["source_version_id"], "span_id": ref["span_id"]}
                         for ref in refs]
        error = contract["measurement_error"]
        identity = error["outcome_series_id"]
        # Competing current contracts require a knowledge review. Never choose one by row order.
        if identity in contracts:
            contracts[identity] = None
            continue
        contracts[identity] = {
            **contract, "authority_receipt": receipt,
            "measurement_error": {**error, "evidence_refs": evidence_refs,
                                  "available_at": receipt["available_at"], "authority_receipt": receipt},
            "trend_design": {**contract["trend_design"], "assumption_evidence_refs": evidence_refs},
        }
    return {key: value for key, value in contracts.items() if value is not None}
