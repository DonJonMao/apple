"""Availability proof for the existing reviewed progression permissions.

The current permission checks remain mandatory. An older cutoff additionally
requires a dated receipt for the exact current rule, claim and source version.
Frozen advice carries its original receipt when rules subsequently change.
"""
from __future__ import annotations

import json

from healthzip.science.contracts import instant


def _visible(value, cutoff):
    try:
        return instant(value) <= cutoff
    except (ValueError, TypeError):
        return False


def _source_visibility(lib, span, cutoff):
    row = lib.sources.execute(
        "SELECT v.created_at AS acquired_at,v.identity_status,s.updated_at,s.scientific_state,s.scientific_epoch "
        "FROM version v JOIN source s ON s.source_id=v.source_id WHERE v.version_id=? AND s.source_id=?",
        (span["source_version_id"], span["source_id"]),
    ).fetchone()
    if not row or not all(_visible(row[key], cutoff) for key in ("acquired_at", "updated_at")):
        return None
    version_id = span["source_version_id"]
    if row["identity_status"] != "matched":
        reviews = lib.sources.execute(
            "SELECT created_at FROM source_review WHERE version_id=? AND source_id=? AND decision='identity_matched'",
            (version_id, span["source_id"]),
        )
        if not any(_visible(review["created_at"], cutoff) for review in reviews):
            return None
    if row["scientific_state"] == "corrected_pending_review":
        clearance = lib.sources.execute(
            "SELECT created_at FROM source_version_clearance WHERE version_id=? AND source_id=? AND scientific_epoch=?",
            (version_id, span["source_id"], row["scientific_epoch"]),
        ).fetchone()
        if not clearance or not _visible(clearance["created_at"], cutoff):
            return None
    return {**span, "source_version_available_at": row["acquired_at"],
            "source_status_available_at": row["updated_at"]}


def _core_receipt(lib, kind, identity, version, cutoff, releases):
    table, key, approval = (
        ("application_rule", "rule_id", "activated") if kind == "rule"
        else ("source_claim", "claim_id", "verified")
    )
    newest = lib.theories.execute(
        "SELECT id,action,created_at FROM core_lifecycle WHERE object_type=? AND object_id=? AND version=? ORDER BY id DESC LIMIT 1",
        (kind, identity, version),
    ).fetchone()
    if newest:
        if newest["action"] != approval or not _visible(newest["created_at"], cutoff):
            return None
        return {"kind": kind, "identity": identity, "version": version, "availability": "dated_review_event",
                "receipt_id": newest["id"], "available_at": newest["created_at"]}
    # Earlier schema versions stored immutable approvals without insertion
    # times. A release with the exact stored rule/claim supplies the receipt.
    live = lib.theories.execute(f"SELECT * FROM {table} WHERE {key}=? AND version=?",
                               (identity, version)).fetchone()
    member_key = "rules" if kind == "rule" else "claims"
    for release, members in releases:
        if live and any(member == dict(live) for member in members.get(member_key, [])):
            return {"kind": kind, "identity": identity, "version": version, "availability": "immutable_release",
                    "release_id": release["release_id"], "release_sha256": release["sha256"],
                    "available_at": release["created_at"]}
    return None


def _legacy_receipt(lib, identity, version, cutoff):
    review = lib.theories.execute(
        "SELECT r.id,r.created_at FROM theory t JOIN theory_review r ON r.theory_id=t.theory_id AND r.version=t.version "
        "AND r.payload_json=t.review_json WHERE t.theory_id=? AND t.version=? AND r.decision='approved' "
        "ORDER BY r.id DESC LIMIT 1", (identity, version),
    ).fetchone()
    lifecycle = lib.theories.execute(
        "SELECT id,status,created_at FROM theory_lifecycle WHERE theory_id=? AND version=? ORDER BY id DESC LIMIT 1",
        (identity, version),
    ).fetchone()
    if (not review or lifecycle and lifecycle["status"] != "approved"
            or not all(_visible(row["created_at"], cutoff) for row in (review, lifecycle) if row)):
        return None
    return {"kind": "theory", "identity": identity, "version": version, "availability": "dated_review_event",
            "receipt_id": review["id"], "available_at": review["created_at"],
            "lifecycle_id": lifecycle["id"] if lifecycle else None,
            "lifecycle_available_at": lifecycle["created_at"] if lifecycle else None}


def visible_principles(lib, principles, cutoff_time, release_id=None, *, environment_kind="production"):
    """Preserve rule math/applicability; close individual undated permissions."""
    cutoff = instant(cutoff_time)
    releases = []
    if any(rule.get("rule_id") for rule in principles):
        releases = [(row, json.loads(row["manifest_json"])) for row in lib.theories.execute(
            "SELECT * FROM core_release ORDER BY rowid DESC") if _visible(row["created_at"], cutoff)]
    release_visible = not release_id or any(row["release_id"] == release_id for row, _ in releases)
    if not release_visible:
        release = lib.theories.execute("SELECT created_at FROM theory_release WHERE release_id=?", (release_id,)).fetchone()
        release_visible = bool(release and _visible(release["created_at"], cutoff))
    accepted, excluded = [], []
    for rule in principles:
        identity, version = rule["theory_id"], rule["version"]
        if rule.get("reviewer_kind") == "synthetic_fixture" and environment_kind != "synthetic_test":
            excluded.append({"theory_id": identity, "version": version,
                             "reason": "synthetic_rule_not_production_authority"})
            continue
        receipts = ([_core_receipt(lib, "rule", identity, version, cutoff, releases)] + [
            _core_receipt(lib, "claim", claim["claim_id"], claim["version"], cutoff, releases)
            for claim in rule["claim_refs"]
        ] if rule.get("rule_id") else [_legacy_receipt(lib, identity, version, cutoff)])
        spans = [_source_visibility(lib, span, cutoff) for span in rule["evidence_spans"]]
        if not release_visible or not _visible(rule.get("reviewed_at"), cutoff) or not all(receipts) or not all(spans):
            excluded.append({"theory_id": identity, "version": version,
                             "reason": "rule_or_evidence_availability_unverified_at_cutoff"})
        else:
            accepted.append({**rule, "authority_receipts": receipts, "evidence_spans": spans})
    return accepted, excluded
