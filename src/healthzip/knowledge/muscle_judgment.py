"""Exact source evidence and destination-scoped permissions for muscle judgment."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, time, timezone
from urllib.parse import urlsplit, urlunsplit

from healthzip.science.contracts import canonical_hash, instant

from .authority_time import _core_receipt, _source_visibility, _visible
from .core import _claim
from .rights import _declared_cc_licenses, usage_rejection
from .store import digest, dumps, now

VERSION = "muscle-judgment-source-purpose-1"
_GRANTED = "muscle_judgment_purpose_granted"
_REVOKED = "muscle_judgment_purpose_revoked"
TOPICS = ("specificity", "order", "effort", "reliability", "representation", "volume", "sleep", "missingness")
_OUTCOMES = frozenset({"fixed_load_repetitions", "duration", "distance", "measured_one_rm",
                       "strength", "hypertrophy", "physical_function"})
_ALIASES = {
    "repetitions": "fixed_load_repetitions", "reps": "fixed_load_repetitions",
    "fixed_load_repetition": "fixed_load_repetitions", "seconds": "duration", "metres": "distance",
    "direct_1rm": "measured_one_rm", "1rm": "measured_one_rm",
}
_MAX_PASSAGE = 2000
_EXCLUDED_SECTIONS = {"abstract", "bibliography", "references", "front matter", "table of contents"}
_METHODS = {
    "CORE-CLAIM-SPECIFICITY": (
        "specificity", "support", _OUTCOMES, "training_stimulus_specificity", ()
    ),
    "CORE-CLAIM-S1-PHYSICAL-PERFORMANCE-EVIDENCE": (
        "specificity", "limit", {"physical_function"}, "evidence_and_individual_prediction_limits", ()
    ),
    "V15-CLAIM-MEASURED-ONE-RM-RELIABILITY-SCOPE": (
        "reliability", "limit", {"measured_one_rm"}, None, ()
    ),
    "V15-CLAIM-RIR-PREPRINT-METHOD-LIMITS": (
        "effort", "limit", {"fixed_load_repetitions"}, None, ("direct_rir",)
    ),
    "MASTER-SLEEP-ORDER": (
        "sleep", "limit", {"fixed_load_repetitions", "strength", "measured_one_rm"}, None, ("paired_sleep",)
    ),
}


def _endpoint_identity(endpoint):
    """Keep credential-free destination identity and no capability token."""
    parts = urlsplit(endpoint or "")
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise ValueError("A credential-free HTTP(S) model endpoint is required")
    port = parts.port
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != (443 if parts.scheme == "https" else 80):
        host = f"{host}:{port}"
    return canonical_hash([VERSION, urlunsplit((parts.scheme, host, parts.path.rstrip("/"), "", ""))])


def _check_span(workbench, span_id, *, cutoff=None):
    lib = workbench.lib
    span = lib.span(span_id, include_metadata=False)
    if not span:
        return None, "span_missing"
    allowed, reason = lib.eligible(span, material="fulltext")
    if not allowed:
        return None, reason
    if span["kind"] not in {"paragraph", "definition", "section"}:
        return None, "passage_requires_supported_context"
    section = {part.strip() for part in re.split(r"[/›>]", (span.get("section_path") or "").casefold())}
    value = span["text"].strip()
    if (section & _EXCLUDED_SECTIONS
            or (len(value) < 40 or not len(value.split()) >= 8 and len(value) < 80)):
        return None, "not_original_body_passage"
    if len(value) > _MAX_PASSAGE:
        return None, "passage_requires_a_reviewed_smaller_excerpt"
    if digest(span["text"].encode()) != span["text_hash"]:
        return None, "source_text_hash_mismatch"
    structure = json.loads(span["structured_json"])
    if (structure.get("missing_footnotes") or structure.get("missing_pages") or structure.get("table_overlap_indices")
            or structure.get("placeholder") or structure.get("unwritten")):
        return None, "passage_requires_complete_reviewed_context"
    if cutoff is not None and not _source_visibility(lib, {
        "source_id": span["source_id"], "source_version_id": span["version_id"],
    }, cutoff):
        return None, "source_version_not_available_at_cutoff"
    return span, None


def _purpose_rejection(span, purpose, commercial):
    rights = json.loads(span["rights_json"])
    if usage_rejection(rights, "commercial" if commercial else "local_noncommercial"):
        return "source_usage_scope_not_cleared"
    if purpose == "display":
        if rights.get("display_allowed") is False or rights.get("local_display_allowed") is False:
            return "source_display_not_permitted"
        return None
    licenses = _declared_cc_licenses(rights)
    permitted = {"CC0", "CC-BY"} if commercial else {"CC0", "CC-BY", "CC-BY-NC"}
    if not licenses or not licenses <= permitted or not rights.get("scope_policy_version"):
        return "license_not_cleared_for_model_or_export"
    if purpose == "model_input" and rights.get("model_input_allowed") is False:
        return "source_model_input_not_permitted"
    if purpose == "export" and (rights.get("export_allowed") is False
            or not rights.get("redistribution_allowed") or rights.get("derivative_redistribution_allowed") is False):
        return "source_export_not_permitted"
    return None


def _active_permission(workbench, span_id, destination, commercial):
    rows = workbench.lib.sources.execute(
        "SELECT id,decision,rationale,created_at FROM source_review "
        "WHERE decision IN (?, ?) AND version_id=? ORDER BY id DESC",
        (_GRANTED, _REVOKED, span_id.rsplit(":", 1)[0]),
    )
    for row in rows:
        try:
            scope = json.loads(row["rationale"])
        except (TypeError, ValueError):
            continue
        if (scope.get("policy") != VERSION or scope.get("span_id") != span_id
                or scope.get("destination") != destination or scope.get("commercial") is not commercial):
            continue
        if row["decision"] == _REVOKED:
            return None
        return {**scope, "grant_id": canonical_hash([row["id"], row["created_at"], scope])}
    return None


def set_muscle_judgment_permission(workbench, span_id, *, endpoint, reviewer, rationale,
                                   model_input=True, display=False, export=False, commercial=False):
    """Append an explicit permission to the existing source review event ledger."""
    if not (isinstance(reviewer, str) and reviewer.strip() and isinstance(rationale, str) and rationale.strip()
            and all(type(value) is bool for value in (model_input, display, export, commercial))):
        raise ValueError("A named reviewer and purpose/rights evidence are required")
    destination = _endpoint_identity(endpoint)
    enabled = [name for name, allowed in (("model_input", model_input), ("display", display), ("export", export))
               if allowed]
    lib = workbench.lib
    span = lib.span(span_id, include_metadata=False)
    if not span:
        raise ValueError("span_missing")
    if enabled:
        span, reason = _check_span(workbench, span_id)
        if reason:
            raise ValueError(reason)
        for purpose in enabled:
            rejection = _purpose_rejection(span, purpose, commercial)
            if rejection:
                raise ValueError(rejection)
    payload = {"policy": VERSION, "span_id": span_id, "text_hash": span["text_hash"],
               "destination": destination, "commercial": commercial, "purposes": enabled,
               "reason": rationale.strip()}
    with lib.sources:
        lib.sources.execute(
            "INSERT INTO source_review(source_id,version_id,reviewer,decision,rationale,created_at) VALUES(?,?,?,?,?,?)",
            (span["source_id"], span["version_id"], reviewer.strip(), _GRANTED if enabled else _REVOKED,
             dumps(payload), now()),
        )
    return _active_permission(workbench, span_id, destination, commercial)


def _review_time(value):
    if isinstance(value, str) and len(value) == 10:
        return datetime.combine(datetime.fromisoformat(value).date(), time.max, timezone.utc)
    return instant(value)


def _dated_review(workbench, claim, review, parts, cutoff, releases):
    try:
        if not review.get("content_checked") or _review_time(review.get("reviewed_at")) > cutoff:
            return False
    except (TypeError, ValueError):
        return False
    lib = workbench.lib
    if _core_receipt(lib, "claim", claim["claim_id"], claim["version"], cutoff, releases):
        return True
    # Some existing reviewed method claims were bound to dated exact domain edges,
    # before the source-claim lifecycle events were populated.
    rows = lib.theories.execute(
        "SELECT created_at,payload_json FROM knowledge_evidence_edge "
        "WHERE from_type='claim' AND from_id=? AND from_version=?",
        (claim["claim_id"], claim["version"]),
    )
    expected = {part["span_id"]: part["text_hash"] for part in parts}
    return any(_visible(row["created_at"], cutoff) and all(
        {entry["span_id"]: entry.get("text_hash") for entry in json.loads(row["payload_json"]).get("evidence", [])}.get(sid)
        == text_hash for sid, text_hash in expected.items()) for row in rows)


def _method_specs(claim):
    """Only a reviewed claim's declared question, or an explicitly bounded existing claim."""
    entry = _METHODS.get(claim["claim_id"])
    if entry:
        topic, role, outcomes, part_id, requirements = entry
        # Use the specific audited answer part, rather than every passage
        # attached to the claim or its headline.
        if part_id:
            part = next((part for part in claim.get("answer_task", {}).get("answer_parts", [])
                         if part.get("part_id") == part_id), None)
            if not part:
                return []
            return [(topic, role, outcomes, tuple(part["span_ids"]), part["text"], requirements)]
        refs = tuple(sid for link in claim["evidence_links"] for sid in link["span_ids"])
        return [(topic, role, outcomes, refs, claim["statement"], requirements)]
    entries = claim.get("scope", {}).get("muscle_judgment") or []
    bound = {sid for link in claim["evidence_links"] for sid in link["span_ids"]}
    return [
        (item["topic"], item["role"], frozenset(item["outcomes"]), tuple(item["span_ids"]),
         claim["statement"], tuple(item.get("requirements", ())))
        for item in entries
        if (isinstance(item, dict) and item.get("topic") in TOPICS and item.get("role") in {"support", "limit", "counter"}
            and _string_list(item.get("outcomes")) and set(item["outcomes"]) <= _OUTCOMES
            and _string_list(item.get("span_ids")) and set(item["span_ids"]) == bound
            and isinstance(item.get("requirements", []), list)
            and all(type(requirement) is str for requirement in item.get("requirements", [])))
    ]


def _string_list(value):
    return isinstance(value, list) and bool(value) and all(type(item) is str for item in value)


def _claim_rows(workbench):
    return workbench.lib.theories.execute(
        "SELECT claim_id,version,payload_json FROM source_claim WHERE status='verified' AND "
        "(claim_id IN (" + ",".join("?" for _ in _METHODS) + ") "
        "OR json_type(payload_json,'$.scope.muscle_judgment')='array') ORDER BY claim_id, rowid DESC",
        tuple(_METHODS),
    )


def muscle_judgment_permission_choices(workbench):
    return sorted({sid for row in _claim_rows(workbench) for _, _, _, ids, _, _ in
                   _method_specs(json.loads(row["payload_json"])) for sid in ids})


def _reference(workbench, span, spec, claim, grant):
    topic, role, outcomes, ids, statement, requirements = spec
    source = workbench.lib.source(span["source_id"])
    manifest = source["manifest"]
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(manifest.get("doi") or "").strip().casefold())
    study_id = manifest.get("study_identity") or ("doi:" + doi if doi else source["canonical_identity"])
    rights = json.loads(span["rights_json"])
    author = manifest.get("authors") or manifest.get("author")
    return {"span_id": span["span_id"], "source_id": span["source_id"],
            "source_version_id": span["version_id"], "study_id": study_id, "doi": doi or None,
            "title": manifest["title"], "authors": author, "source_url": "https://doi.org/" + doi if doi else manifest.get("canonical_url"),
            "section_path": span["section_path"], "locator": json.loads(span["locator_json"]),
            "text": span["text"], "text_hash": span["text_hash"],
            "license_id": rights.get("license_id"), "license_url": rights.get("license_url"),
            "topic": topic, "role": role, "grant_id": grant["grant_id"], "destination": grant["destination"],
            "commercial": grant["commercial"],
            "claims": [{"claim_id": claim["claim_id"], "claim_version": claim["version"],
                        "proposition": statement, "topic": topic, "role": role,
                        "scope": {**claim["scope"], "applicable_outcomes": sorted(outcomes),
                                  "requirements": list(requirements), "required_span_ids": list(ids)},
                        "limitations": claim["limitations"]}],
            **{purpose + "_allowed": purpose in grant["purposes"] and not _purpose_rejection(span, purpose, grant["commercial"])
               for purpose in ("display", "export")}}


def _candidate_for_spec(workbench, claim, review, bound, spec, cutoff, releases, destination, commercial):
    topic, role, outcomes, ids, statement, requirements = spec
    parts = [part for part in bound if part["span_id"] in ids]
    if len(parts) != len(set(ids)) or not _dated_review(workbench, claim, review, parts, cutoff, releases):
        return [], "claim_or_exact_evidence_unverified_at_cutoff"
    sources = []
    for part in parts:
        span, reason = _check_span(workbench, part["span_id"], cutoff=cutoff)
        if reason:
            return [], reason
        reason = _purpose_rejection(span, "model_input", commercial)
        if reason:
            return [], reason
        grant = _active_permission(workbench, span["span_id"], destination, commercial)
        if not grant or "model_input" not in grant["purposes"] or grant["text_hash"] != span["text_hash"]:
            return [], "destination_model_input_not_authorized"
        sources.append(_reference(workbench, span, spec, claim, grant))
    return sources, None


def retrieve_muscle_judgment(workbench, *, questions, outcomes, cutoff_time, endpoint, commercial=False,
                              context=None, budget=10000):
    """Rank reviewed, licensed exact passages by the observed disagreement."""
    cutoff = instant(cutoff_time)
    supported = {_ALIASES.get(outcome, outcome) for outcome in outcomes} & _OUTCOMES
    topics = (["specificity"] if supported else []) + [
        topic for topic in questions if topic != "specificity" and topic in TOPICS]
    priority = {topic: i for i, topic in enumerate(dict.fromkeys(topics))}
    excluded, candidates, releases = [], [], None
    destination = _endpoint_identity(endpoint)
    for row in _claim_rows(workbench):
        specs = _method_specs(json.loads(row["payload_json"]))
        relevant = [spec for spec in specs if spec[0] in priority]
        if not relevant:
            continue
        identity = {"claim_id": row["claim_id"], "claim_version": row["version"]}
        for spec in relevant:
            topic, role, applicable, ids, statement, requirements = spec
            if not applicable & supported or any((context or {}).get(key) is not True for key in requirements):
                excluded.append({**identity, "topic": topic, "reason": "task_outcome_or_measurement_scope_mismatch"})
                continue
            try:
                claim, review, bound = _claim(workbench, {"claim_id": row["claim_id"], "version": row["version"]})
            except (ValueError, KeyError, sqlite3.Error) as exc:
                excluded.append({**identity, "topic": topic, "reason": str(exc)})
                continue
            if releases is None:
                releases = [(release, json.loads(release["manifest_json"])) for release in
                            workbench.lib.theories.execute("SELECT * FROM core_release ORDER BY rowid DESC")
                            if _visible(release["created_at"], cutoff)]
            sources, reason = _candidate_for_spec(workbench, claim, review, bound, spec, cutoff, releases,
                                                  destination, commercial)
            if sources:
                candidates.append((topic, role, sources))
            else:
                excluded.append({**identity, "topic": topic, "reason": reason})
    result = _select(candidates, priority, budget, excluded)
    studies = {entry["study_id"] for entry in result}
    used_topics = {entry["topic"] for entry in result}
    # The first method supplies the interpretation frame. A separate study and
    # a relevant additional method/boundary are required for case judgment.
    status = "ready" if "specificity" in used_topics and len(used_topics) >= 2 and len(studies) >= 2 else "unavailable"
    return {"status": status, "policy": VERSION, "sources": result, "requested_topics": list(priority),
            "reason": None if status == "ready" else "insufficient_applicable_authorized_source_methods",
            "excluded": excluded, "independent_research_count": len(studies)}


def _select(candidates, priority, budget, excluded):
    selected, roles, studies, seen_methods = {}, set(), {}, set()
    remaining = max(0, min(budget, 14000))
    doi_versions = {}
    for topic, role, passages in sorted(candidates, key=lambda entry: (
            priority[entry[0]], entry[1] != "counter", entry[2][0]["claims"][0]["claim_id"])):
        studies_here = {source["study_id"]: source["source_version_id"] for source in passages}
        dois_here = {source["doi"]: source["source_version_id"] for source in passages if source["doi"]}
        method = passages[0]["claims"][0]
        identity = (method["claim_id"], topic, role)
        if identity in seen_methods:
            continue
        if (any(studies.get(study, version) != version for study, version in studies_here.items())
                or any(doi_versions.get(doi, version) != version for doi, version in dois_here.items())):
            excluded.append({"claim_id": method["claim_id"], "topic": topic, "reason": "same_study_other_version"})
            continue
        if (topic, role) in roles:
            excluded.append({"claim_id": method["claim_id"], "topic": topic, "reason": "lower_rank_for_same_topic_role"})
            continue
        additions = {source["span_id"]: source for source in passages if source["span_id"] not in selected}
        text_size = sum(len(source["text"]) for source in additions.values())
        if text_size > remaining:
            excluded.append({"claim_id": method["claim_id"], "topic": topic,
                             "reason": "complete_passage_group_exceeds_budget",
                             "omitted_span_ids": [source["span_id"] for source in passages]})
            continue
        for source in passages:
            if source["span_id"] in selected:
                selected[source["span_id"]]["claims"].extend(source["claims"])
        selected.update(additions)
        remaining -= text_size
        roles.add((topic, role))
        studies.update(studies_here)
        doi_versions.update(dois_here)
        seen_methods.add(identity)
    return list(selected.values())


def read_muscle_judgment_span(workbench, reference, *, purpose="display"):
    """Read exact frozen member under its original still-live purpose receipt."""
    if purpose not in {"display", "export", "model_input"}:
        raise ValueError("unknown source purpose")
    span_id = reference.get("span_id", "")
    span, reason = _check_span(workbench, span_id)
    if reason:
        return {"status": "withheld", "reason": reason}
    if (reference.get("source_id"), reference.get("source_version_id"), reference.get("text_hash")) != (
        span["source_id"], span["version_id"], span["text_hash"]
    ):
        return {"status": "withheld", "reason": "frozen_source_identity_mismatch"}
    commercial = reference.get("commercial", False)
    grant = _active_permission(workbench, span_id, reference.get("destination"), commercial)
    if (not grant or (purpose == "model_input" and grant["grant_id"] != reference.get("grant_id"))
            or grant["text_hash"] != span["text_hash"]
            or purpose not in grant["purposes"]):
        return {"status": "withheld", "reason": "source_purpose_permission_changed"}
    if reason := _purpose_rejection(span, purpose, commercial):
        return {"status": "withheld", "reason": reason}
    claims = reference.get("claims") or []
    if not claims:
        return {"status": "withheld", "reason": "frozen_claim_binding_missing"}
    for method in claims:
        try:
            claim, _, exact = _claim(workbench, {"claim_id": method["claim_id"], "version": method["claim_version"]})
            same_method = any(spec[0] == method.get("topic") and spec[1] == method.get("role")
                              and span_id in spec[3] for spec in _method_specs(claim))
        except (ValueError, KeyError, sqlite3.Error):
            same_method = False
        if not (same_method and any(row["span_id"] == span_id and row["text_hash"] == span["text_hash"] for row in exact)):
            return {"status": "withheld", "reason": "frozen_claim_binding_changed"}
    return {"status": "permitted", "title": reference.get("title"), "section_path": span["section_path"],
            "locator": json.loads(span["locator_json"]), "text": span["text"] if purpose == "display" else None}


def muscle_judgment_evidence_current(workbench, sources, *, cutoff_time, endpoint, commercial=False):
    destination, cutoff = _endpoint_identity(endpoint), instant(cutoff_time)
    return bool(sources) and all(
        entry.get("destination") == destination and entry.get("commercial") is commercial
        and _check_span(workbench, entry["span_id"], cutoff=cutoff)[0] is not None
        and read_muscle_judgment_span(workbench, entry, purpose="model_input")["status"] == "permitted"
        for entry in sources
    )
