"""Fixed metric/task routing and permission-first hybrid public evidence retrieval."""
from __future__ import annotations

import copy
import json
import math
import threading
import time
from collections import Counter, OrderedDict

from . import domains, query_forms, table_projection, vector_index
from . import rights as source_rights
from .applicability import context_match
from .model_services import ModelUnavailable, load_services, rerank_windows
from .retrieval import tokens
from .store import digest, dumps, now
from .transactions import atomic

MODES = {"lexical", "dense", "hybrid", "hybrid_rerank"}
RETRIEVAL_VERSION = "metric-hybrid-1.6.2"
CANDIDATE_SCOPE_VERSION = "reviewed-metric-candidates-1.5.0"
CANDIDATE_SCOPES = {"all", "reviewed_metric"}
METRIC_EVIDENCE_CONTEXT_VERSION = "computed-evidence-context-1.5.0"


def _direct_rir_only(metric_id, value):
    """A source about reported RIR cannot validate an RPE conversion.

    Read the already computed result, including every displayed comparison;
    caller context cannot assert this observation identity.
    """
    def observed(number):
        return (isinstance(number, (int, float)) and not isinstance(number, bool)
                and 0 <= number < math.inf)

    if metric_id == 'STR-10':
        return bool(isinstance(value, list) and value and all(
            isinstance(row, dict) and row.get('converted') is False
            and observed(row.get('rir')) and row.get('rir_interval') is None for row in value))
    if metric_id == 'STR-14' and isinstance(value, dict):
        comparisons = [value]
        series = value.get('comparison_series', [])
        if not isinstance(series, list):
            return False
        for item in series:
            if not isinstance(item, dict) or not isinstance(item.get('value'), dict):
                return False
            comparisons.append(item['value'])
        return all(observed(row.get('rir_before')) and observed(row.get('rir_after')) for row in comparisons)
    return False


def evidence_context(metric_id, metric_result, context=None, computed_question=None):
    """Overwrite caller effort assertions using locally computed observations."""
    from healthzip.analytics.question_context import derived_evidence_context

    context = dict(context or {})
    context.pop('question_evidence', None)
    direct = _direct_rir_only(metric_id, (metric_result or {}).get('value'))
    if computed_question is not None:
        matched = isinstance(computed_question, dict) and computed_question.get('id') == metric_id
        derived = derived_evidence_context(computed_question if matched else None)
        context['question_evidence'] = derived
        direct = derived['direct_rir_only']
        if metric_id == 'W1':
            context['measurement_protocol'] = 'direct_RIR' if direct else None
    context['metric_evidence'] = {'version': METRIC_EVIDENCE_CONTEXT_VERSION, 'direct_rir_only': direct}
    return context


def _version_source_metadata(w, source, version_id, cache):
    """An author manuscript keeps its own citation, separate from the work."""
    if version_id not in cache:
        row = w.lib.sources.execute(
            "SELECT CASE WHEN json_type(metadata_json,'$.bibliographic_version')='object' "
            "THEN json_extract(metadata_json,'$.bibliographic_version') END FROM version WHERE version_id=?",
            (version_id,)).fetchone()
        value = json.loads(row[0]) if row and isinstance(row[0], str) else None
        cache[version_id] = value if isinstance(value, dict) else {}
    citation = {key: source.get(key) for key in ('title', 'year', 'authors', 'edition_id', 'canonical_url')}
    overrides = cache[version_id]
    if overrides:
        citation['canonical_work_url'] = source.get('canonical_url')
        citation.update({key: overrides[key] for key in (
            'title', 'year', 'authors', 'canonical_url', 'doi', 'publication_stage',
            'version_label', 'related_published_doi') if key in overrides})
    return citation


def _lexical(query, candidates):
    query_terms = set(tokens(query))
    bags = {c["candidate_id"]: Counter(tokens(c["content"] + " " + c["section_path"])) for c in candidates}
    frequencies = Counter(token for bag in bags.values() for token in query_terms if token in bag)
    scores = {}
    for identity, bag in bags.items():
        scores[identity] = sum((1+math.log(bag[token])) * math.log(1+(len(candidates)+1)/(frequencies[token]+1))
                               for token in query_terms if bag[token])
    ranked = sorted((identity for identity in bags if scores[identity] > 0), key=lambda i: (-scores[i], i))
    return ranked


def reciprocal_rank_fusion(rankings, *, constant=60):
    """Ranks alone are fused; lexical/vector/relevance scores are never summed."""
    scores = Counter()
    if type(constant) is not int or constant <= 0:
        raise ValueError("positive_rrf_constant_required")
    for ranking in rankings:
        if len(ranking) != len(set(ranking)):
            raise ValueError("duplicate_rank_identity")
        for position, identity in enumerate(ranking, 1):
            scores[identity] += 1 / (constant + position)
    return sorted(scores, key=lambda key: (-scores[key], key))


def _release(w, release_id):
    if release_id is None:
        return None, None, {"release_id": None, "membership": "current"}, None
    row = w.lib.theories.execute("SELECT manifest_json,sha256 FROM core_release WHERE release_id=?", (release_id,)).fetchone()
    if row:
        refs = {(c["claim_id"], c["version"]) for c in json.loads(row[0])["claims"]}
        from .core import _claim
        span_ids = set()
        for identity, version in refs:
            try:
                _, _, evidence = _claim(w, {"claim_id": identity, "version": version})
                span_ids.update(e["span_id"] for e in evidence)
            except ValueError:
                continue
        return span_ids, refs, {"release_id": release_id, "sha256": row[1], "membership": "frozen_core_claim_spans_current_validity"}, None
    from .revisions import knowledge_authority_clock
    # Cache only immutable membership, scoped to this open workbench. Eligibility,
    # conflicts and current rights are still resolved on every retrieval.
    token = knowledge_authority_clock(w.root)[2]
    row = w.lib.sources.execute("SELECT sha256 FROM index_release WHERE release_id=?", (release_id,)).fetchone()
    if not row:
        raise ValueError("unknown_retrieval_release")
    cache_key = (release_id, row[0], token)
    cached = getattr(w, '_index_membership', None)
    if not w.lib.sources.in_transaction and cached and cached[0] == cache_key:
        manifest, span_ids, refs = cached[1:]
    else:
        record = w.lib.sources.execute("SELECT manifest_json FROM index_release WHERE release_id=?", (release_id,)).fetchone()
        if not record:
            raise ValueError("unknown_retrieval_release")
        manifest = json.loads(record[0])
        refs = {(c['claim_id'], c['version']) for c in manifest.get('claim_refs', [])}
        span_ids = frozenset(manifest.get('span_ids', []))
        if not w.lib.sources.in_transaction:
            w._index_membership = (cache_key, manifest, span_ids, refs)
    if manifest.get("schema") != "metric-index-release-1.5.0":
        raise ValueError("incompatible_index_release")
    if manifest.get("profile_sha256") != digest(dumps(domains.configuration()).encode()):
        raise ValueError("frozen_profile_configuration_changed")
    if (manifest.get('observation_profile_sha256') is not None
            and manifest['observation_profile_sha256'] != digest(dumps(domains.observation_configuration()).encode())):
        raise ValueError('frozen_observation_profile_configuration_changed')
    if (manifest.get('query_forms_sha256') is not None
            and manifest['query_forms_sha256'] != query_forms.identity()):
        raise ValueError('frozen_query_forms_configuration_changed')
    if (manifest.get('candidate_scope_version') is not None
            and manifest['candidate_scope_version'] != CANDIDATE_SCOPE_VERSION):
        raise ValueError('frozen_candidate_scope_configuration_changed')
    if (manifest.get('metric_evidence_context_version') is not None
            and manifest['metric_evidence_context_version'] != METRIC_EVIDENCE_CONTEXT_VERSION):
        raise ValueError('frozen_metric_evidence_context_changed')
    return span_ids, refs, {"release_id": release_id, "sha256": row[0],
        "membership": "frozen_index_and_bindings_current_validity", "edge_ids": list(manifest['edge_ids']),
        "query_forms_sha256": manifest.get('query_forms_sha256'),
        "candidate_scope_version": manifest.get('candidate_scope_version'),
        "projection_set_ids": manifest.get('projection_set_ids', {})}, manifest['unit_assignments']


def _claim_links(w, context, allowed_refs):
    from .core import _answer_revision, _claim
    rows = list(w.lib.theories.execute("SELECT * FROM source_claim ORDER BY claim_id,version"))
    if allowed_refs is not None:
        rows = [r for r in rows if (r["claim_id"], r["version"]) in allowed_refs]
    replaced = set()
    for row in rows:
        predecessor = _answer_revision(w, json.loads(row["payload_json"]))
        if predecessor:
            replaced.add((predecessor["claim_id"], predecessor["version"]))
    links, accepted, excluded = {}, {}, []
    roles = set(context.get("corpus_roles", ["core", "research"]))
    for row in rows:
        ref = (row["claim_id"], row["version"])
        try:
            if ref in replaced:
                raise ValueError("answer_version_replaced")
            claim, review, evidence = _claim(w, {"claim_id": ref[0], "version": ref[1]})
            matched, reason = context_match(claim.get("conditions", []), context)
            if not matched:
                raise ValueError(reason)
            if any(not set(s["corpus_roles"]) & roles for s in evidence):
                raise ValueError("corpus_partition_excluded")
            spans = [w.lib.span(e["span_id"], include_metadata=False) for e in evidence]
            for span in spans:
                rejection = source_rights.usage_rejection(
                    json.loads(span['rights_json']), context.get('usage_scope', 'local_noncommercial'))
                if rejection:
                    raise ValueError(rejection)
        except ValueError as exc:
            excluded.append({"claim_id": ref[0], "claim_version": ref[1], "reason": str(exc)})
            continue
        accepted[ref] = {"review": {"reviewer_kind": review["reviewer_kind"],
            "claims": [{"text": claim["statement"]}]},
            "scope": claim['scope'], "limitations": claim['limitations'],
            "spans": spans}
        for span in evidence:
            links.setdefault(span["span_id"], []).append({"claim_id": ref[0], "claim_version": ref[1]})
    return links, accepted, excluded


def eligible_candidates(w, requested_domains, context, release_id, *, reviewed_only=False):
    domains.ensure_schema(w)
    vector_index.ensure_schema(w)
    allowed_spans, allowed_refs, release, frozen_assignments = _release(w, release_id)
    links, claims, excluded = _claim_links(w, context, allowed_refs)
    # Ownership survives revocation. A rejected claim's exact evidence cannot
    # silently re-enter through the unreviewed-document path.
    owned = set()
    for row in w.lib.theories.execute("SELECT payload_json FROM source_claim"):
        for link in json.loads(row[0]).get("evidence_links", []):
            owned.update(link["span_ids"])
    roles = set(context.get("corpus_roles", ["core", "research"]))
    if not roles or not roles <= {"core", "research"}:
        raise ValueError("metric_retrieval_science_partitions_only")
    # A complete reviewed group can only contain accepted claim evidence,
    # including every explicitly linked prerequisite. Push this necessary
    # condition before reading unrelated full text. All claims stay available
    # for conflict checks and the complete-group gate below is unchanged.
    matches = vector_index.current_units(w, requested_domains, span_ids=links if reviewed_only else None)
    excluded.extend(vector_index.prefiltered_version_groups(w))
    candidates, version_metadata = [], {}
    sources, eligibility, rights_checks = {}, {}, {}
    source_revision = None
    for row in matches:
        assignment = frozen_assignments.get(row['span_id']) if frozen_assignments is not None else vector_index.unit_assignment(w, row)
        if assignment is None:
            continue
        assigned = assignment['domains']
        if not set(assigned).intersection(requested_domains):
            continue
        sid = row["span_id"]
        if sid in owned and sid not in links:
            excluded.append({"span_id": sid, "reason": "claim_rejected_no_background_bypass"})
            continue
        if allowed_spans is not None and sid not in allowed_spans:
            excluded.append({"span_id": sid, "reason": "outside_frozen_release"})
            continue
        span = w.lib.span(sid, include_metadata=False)
        # Many units share one version and exactly the same component rights.
        # Reuse only within this synchronous candidate scan, invalidating on
        # writes from either this connection or another connection. Selected
        # evidence still passes the existing _still_current checks afterward.
        revision = (w.lib.sources.execute("PRAGMA data_version").fetchone()[0], w.lib.sources.total_changes)
        if revision != source_revision:
            sources.clear()
            eligibility.clear()
            rights_checks.clear()
            version_metadata.clear()
            source_revision = revision
        eligibility_key = tuple(span[key] for key in (
            "source_id", "version_id", "identity_status", "material_type", "rights_json")) if span else None
        if eligibility_key not in eligibility:
            eligibility[eligibility_key] = w.lib.eligible(span, "fulltext") if span else (False, "missing_span")
        ok, why = eligibility[eligibility_key]
        if not ok:
            excluded.append({"span_id": sid, "reason": why})
            continue
        if not span["text"].strip():
            excluded.append({"span_id": sid, "reason": "empty_structured_unit"})
            continue
        if span["source_id"] not in sources:
            sources[span["source_id"]] = w.lib.source(span["source_id"])["manifest"]
        source = sources[span["source_id"]]
        if not set(source.get("corpus_roles", ["research"])) & roles:
            excluded.append({"span_id": sid, "reason": "corpus_partition_excluded"})
            continue
        # Unknown claim applicability never becomes applicable because its raw
        # excerpt is present in an index; such excerpts are reading-only.
        if span["rights_json"] not in rights_checks:
            rights = json.loads(span["rights_json"])
            rights_checks[span["rights_json"]] = (rights,
                source_rights.usage_rejection(rights, context.get("usage_scope", "local_noncommercial")),
                source_rights.noncommercial_only(rights))
        rights, rejection, noncommercial = rights_checks[span["rights_json"]]
        if rejection:
            excluded.append({"span_id": sid, "reason": rejection})
            continue
        candidates.append({"candidate_id": sid, "source_id": span["source_id"], "source_version": span["version_id"],
            "claim_refs": links.get(sid, []), "span_id": sid, "domains": sorted(set(assigned) & set(requested_domains)),
            "domain_assignment_status": assignment['status'], "domain_review_id": assignment['review_id'],
            "locator": json.loads(span["locator_json"]),
            "section_path": span["section_path"], "parent_section_id": row["parent_id"],
            "applicability": {"status": "reviewed_claim_conditions_match" if sid in links else "unreviewed_source_reading_only"},
            "applicability_status": "matched" if sid in links else "not_reviewed_for_metric_inference",
            "rights_status": {**{key: rights.get(key) for key in ("status", "license_id", "index_allowed", "rights_scope")},
                "noncommercial_only": noncommercial,
                "usage_policy_version": source_rights.USAGE_POLICY_VERSION},
            "review_status": "claim_checked" if sid in links else "source_only_claim_review_pending",
            "content": span["text"], "input_content_hash": span["text_hash"], "kind": span["kind"],
            "evidence_role": "reviewed_claim_evidence" if sid in links else "background_only",
            "source_metadata": _version_source_metadata(w, source, span['version_id'], version_metadata)})
        if release_id is not None:
            # Old frozen releases have no structural children. They never silently
            # acquire a projection created after their membership was frozen.
            candidates[-1]['allowed_projection_set_id'] = release.get('projection_set_ids', {}).get(sid, '')
    return candidates, claims, excluded, release


def _dense(w, provider, query, candidates):
    try:
        import numpy as np
    except ImportError:
        np = None
    vector = vector_index.cached(w, provider, query, "query")
    if vector is None:
        vector = provider.embed_queries([query])[0]
        vector_index.save_vectors(w, provider, [query], [vector], "query")
    similarities, missing = {}, 0

    def similarity(doc):
        if len(doc) != len(vector):
            raise ModelUnavailable("query_document_dimension_mismatch")
        return float(np.dot(doc, vector)) if np is not None else sum(a*b for a, b in zip(doc, vector))

    for candidate in candidates:
        doc = vector_index.cached(w, provider, candidate["content"], "document")
        if doc is not None:
            similarities[candidate['candidate_id']] = similarity(doc)
            continue
        span = w.lib.span(candidate['span_id'], include_metadata=False)
        if (not span or not w.lib.eligible(span, 'fulltext')[0]
                or span['text_hash'] != candidate['input_content_hash']):
            missing += 1
            continue
        try:
            projection = table_projection.current(w, span, allowed_id=candidate.get('allowed_projection_set_id'))
        except (ValueError, TypeError, KeyError):
            raise ModelUnavailable('table_projection_manifest_integrity_invalid') from None
        if projection is None:
            missing += 1
            continue
        scores = []
        for child in projection['children']:
            child_doc = vector_index.cached_hash(w, provider, child['input_hash'], 'document')
            if child_doc is not None:
                scores.append((similarity(child_doc), child))
        info = {"projection_set_id": projection['projection_set_id'], "projection_version": table_projection.VERSION,
            "parent_span_id": candidate['span_id'], "parent_text_hash": span['text_hash'],
            "expected_child_vectors": len(projection['children']), "available_child_vectors": len(scores),
            "complete": len(scores) == len(projection['children']),
            "aggregation": "max_child_cosine_complete_projection", "original_parent_returned": True}
        candidate['dense_projection'] = info
        if not info['complete']:
            missing += 1
            continue  # A subset of rows cannot masquerade as a complete searchable table.
        score, winner = sorted(scores, key=lambda item: (-item[0], item[1]['child_id']))[0]
        info['winning_child'] = winner
        info['winning_cosine'] = score
        similarities[candidate['candidate_id']] = score
    return sorted(similarities, key=lambda key: (-similarities[key], key)), missing


def _edge_current(w, payload):
    return all((span := w.lib.span(e["span_id"], include_metadata=False))
               and span["text_hash"] == e["text_hash"] and w.lib.eligible(span, "fulltext")[0]
               for e in payload["evidence"])


def _claim_requirements(w, reference, claims, context, allowed_edges, path=()):
    """Close only explicit required_by claim edges; cycles never authorize inference."""
    from .core import _claim
    if reference in path or reference not in claims:
        return None
    try:
        claim, _, _ = _claim(w, {"claim_id": reference[0], "version": reference[1]})
        if not context_match(claim.get("conditions", []), context)[0]:
            return None
    except ValueError:
        return None
    span_ids = {s["span_id"] for s in claims[reference]["spans"]}
    dependencies = set()
    for row in w.lib.theories.execute("""SELECT * FROM knowledge_evidence_edge
            WHERE relation='required_by' AND to_type='claim' AND to_id=? AND to_version=? ORDER BY edge_id""", reference):
        if allowed_edges is not None and row["edge_id"] not in allowed_edges:
            continue
        payload = json.loads(row["payload_json"])
        matched, reason = context_match(payload["applicability"], context)
        if not matched:
            if reason.startswith("scope_mismatch:"):
                continue
            return None  # Unknown applicability is not proof that a prerequisite is unnecessary.
        if row["from_type"] != "claim" or not _edge_current(w, payload):
            return None
        ref = (row["from_id"], row["from_version"])
        required = _claim_requirements(w, ref, claims, context, allowed_edges, (*path, reference))
        if required is None:
            return None
        span_ids.update(required[0])
        dependencies.update({ref, *required[1]})
    return span_ids, dependencies


def _metric_claims(w, metric_id, claims, selected, context, allowed_edges=None):
    from .core import _claim
    matches, conflicts = [], []
    all_ids = {("claim", key[0], key[1]) for key in claims}
    related = w.lib.theories.execute(
        "SELECT * FROM knowledge_evidence_edge WHERE to_type='metric' AND to_id=? ORDER BY edge_id", (metric_id,)
    ).fetchall()
    related_claims = {('claim', row['from_id'], row['from_version']) for row in related
                      if row['from_type'] == 'claim'
                      and row['to_version'] == domains.profile_version(metric_id)
                      and (allowed_edges is None or row['edge_id'] in allowed_edges)}
    # A conflict in an explicit prerequisite also affects the dependent claim,
    # even when that prerequisite has no direct edge to this metric.
    for _, identity, version in tuple(related_claims):
        required = _claim_requirements(w, (identity, version), claims, context, allowed_edges)
        if required:
            related_claims.update(('claim', *ref) for ref in required[1])
    conflict_rows = w.lib.theories.execute(
        "SELECT * FROM knowledge_evidence_edge WHERE relation='conflicts_with' ORDER BY edge_id"
    ).fetchall()
    for row in [*related, *conflict_rows]:
        if allowed_edges is not None and row['edge_id'] not in allowed_edges and row['relation'] != 'conflicts_with':
            continue
        payload = json.loads(row["payload_json"])
        if not context_match(payload["applicability"], context)[0]:
            continue
        if not _edge_current(w, payload):
            continue
        if row["relation"] == "conflicts_with":
            endpoints = [(row["from_type"], row["from_id"], row["from_version"]), (row["to_type"], row["to_id"], row["to_version"])]
            if all(endpoint in all_ids for endpoint in endpoints) and any(e in related_claims for e in endpoints):
                conflicts.append(payload)
        if (row["relation"] in {"applies_to", "limits", "defines", "required_by"} and row["from_type"] == "claim"
                and row["to_type"] == "metric" and row["to_id"] == metric_id
                and row["to_version"] == domains.profile_version(metric_id)
                and (row["from_id"], row["from_version"]) in claims):
            try:
                _claim(w, {'claim_id': row['from_id'], 'version': row['from_version']})
            except ValueError:
                continue
            candidate = claims[(row["from_id"], row["from_version"])]
            span_ids = {s["span_id"] for s in candidate["spans"]}
            required = _claim_requirements(w, (row["from_id"], row["from_version"]), claims, context, allowed_edges)
            if required is None:
                continue
            required_ids, dependencies = required
            edge_ids = {e["span_id"] for e in payload["evidence"]}
            checked = (payload.get("application_review", {}).get("application_checked") is True
                       and payload.get("evidence_types") and edge_ids <= span_ids)
            if span_ids and required_ids <= selected.keys() and checked and all(
                    selected[s]["domain_assignment_status"] == "content_checked" for s in required_ids):
                prerequisites = [{"claim_id": ref[0], "claim_version": ref[1], "scope": claims[ref]["scope"],
                    "limitations": claims[ref]["limitations"]} for ref in sorted(dependencies)]
                matches.append({"claim_id": row["from_id"], "claim_version": row["from_version"],
                    "statements": [c["text"] for c in candidate["review"]["claims"]], "evidence_span_ids": sorted(required_ids),
                    "direct_evidence_span_ids": sorted(span_ids),
                    "required_claim_refs": [{"claim_id": ref[0], "claim_version": ref[1]} for ref in sorted(dependencies)],
                    "required_claims": prerequisites,
                    "metric_relation": row["relation"], "reviewer_kind": candidate["review"].get("reviewer_kind"),
                    "evidence_types": payload["evidence_types"],
                    "answer_bindings": [{**binding, "citation_span_ids": sorted(edge_ids),
                        "application_edge_ref": row["edge_id"]} for binding in payload.get("answer_bindings", [])],
                    "scope": candidate['scope'], "limitations": list(dict.fromkeys([
                        *candidate['limitations'], *(limit for dep in prerequisites for limit in dep['limitations'])])),
                    "domains": sorted({d for sid in required_ids for d in selected[sid]["domains"]}),
                    "application_edge": payload})
    # New application reviews can add a question to one exact claim without
    # duplicating its complete evidence group or rewriting the earlier edge.
    merged = {}
    for match in matches:
        key = (match['claim_id'], match['claim_version'], match['metric_relation'])
        previous = merged.setdefault(key, match)
        if previous is match:
            continue
        for field in ('evidence_types', 'answer_bindings'):
            previous[field] = list({dumps(value): value for value in [*previous[field], *match[field]]}.values())
    return list(merged.values()), conflicts


def claim_conflicts(claim, conflicts):
    """Return only conflicts touching this exact claim version or prerequisites."""
    references = {(claim['claim_id'], claim['claim_version'])}
    references.update((ref['claim_id'], ref['claim_version'])
                      for ref in claim.get('required_claim_refs', []))
    return [conflict for conflict in conflicts if any(
        endpoint.get('type') == 'claim'
        and (endpoint.get('id'), endpoint.get('version')) in references
        for endpoint in (conflict['origin'], conflict['target']))]


def _answers_fit_budget(groups, targets, context, budget):
    """Can complete reviewed groups answer these targets in the one local pass?

    Search only exact answer bindings and whole evidence groups. This allocates
    text spans, never statistical samples, medical priorities or source votes.
    """
    from .topics import answer_targets
    options = [(frozenset(g['evidence_span_ids']), answer_targets(g.get('answer_bindings', []), context) & targets)
               for g in groups]
    options = [(spans, answers) for spans, answers in options if answers and len(spans) <= budget]
    visited = set()

    def fits(remaining, selected):
        if not remaining:
            return True
        key = frozenset(remaining), selected
        if key in visited:
            return False
        visited.add(key)
        target = min(remaining, key=lambda t: sum(t in answers for _, answers in options))
        return any(fits(remaining - answers, selected | spans) for spans, answers in options
                   if target in answers and len(selected | spans) <= budget)

    return fits(targets, frozenset())


def _contract_plan(groups, profile, ranking, k, conflicts, context=None):
    """Find whole reviewed groups covering the available contract within K.

    This is evidence allocation, not new semantic or scientific authority.
    Requirements absent from the legal applicable corpus remain absent; the
    caller still checks the complete original contract after selection.
    """
    required = ({('type', x) for x in profile['required_evidence_types']} |
                {('domain', x) for x in profile.get('required_domains', profile['primary_domains'])})
    ranks = {identity: rank for rank, identity in enumerate(ranking)}
    from .support import target_relations
    targets = set(profile.get('required_answer_targets', []))
    directions = {('answer', target, relation) for g in groups for target in targets
                  for relation in target_relations(target, g.get('answer_bindings', []), context or {})}
    required |= directions
    options = []
    for group in groups:
        spans = frozenset(group['evidence_span_ids'])
        coverage = (({('type', x) for x in group['evidence_types']} |
                     {('domain', x) for x in group['domains']} |
                     {('answer', target, relation) for target in targets
                      for relation in target_relations(target, group.get('answer_bindings', []), context or {})}) & required)
        if coverage and len(spans) <= k and not claim_conflicts(group, conflicts):
            rank = min((ranks.get(x, len(ranking)) for x in group['direct_evidence_span_ids']))
            options.append((group, spans, coverage, rank))
    available = frozenset().union(*(o[2] for o in options))
    best, best_key, visited = None, None, set()

    def visit(remaining, spans, selected):
        nonlocal best, best_key
        if not remaining:
            score = (len(spans), tuple(sorted(options[i][3] for i in selected)),
                     tuple(sorted((options[i][0]['claim_id'], options[i][0]['claim_version']) for i in selected)))
            if best_key is None or score < best_key:
                best, best_key = selected, score
            return
        state = remaining, spans
        if state in visited or best_key is not None and len(spans) > best_key[0]:
            return
        visited.add(state)
        target = min(remaining, key=lambda t: sum(t in o[2] for o in options))
        choices = sorted((i for i, o in enumerate(options) if target in o[2]),
                         key=lambda i: (options[i][3], len(options[i][1]), options[i][0]['claim_id']))
        for i in choices:
            expanded = spans | options[i][1]
            if len(expanded) <= k:
                visit(remaining - options[i][2], expanded, (*selected, i))

    if available:
        visit(available, frozenset(), ())
    return [options[i][0] for i in best] if best is not None else []


def _select_evidence(w, metric_id, profile, claims, by_id, ranking, context, k, allowed_edges):
    """Allocate the same K spans to complete reviewed metric evidence groups.

    A group needs a direct evidence anchor in the retrieval candidate pool.
    Dependencies may expand from that anchor only through exact reviewed links.
    Prefer groups filling an unmet contract requirement, then their best rank.
    No relevance scores or physiological weights are combined here.
    """
    groups, conflicts = _metric_claims(w, metric_id, claims, by_id, context, allowed_edges)
    ranks = {identity: rank for rank, identity in enumerate(ranking)}
    groups = [g for g in groups if set(g["direct_evidence_span_ids"]) & ranks.keys()]
    from .support import target_relations
    answer_targets_required = set(profile.get('required_answer_targets', []))
    has_opposition = any({'supports', 'refutes'} <= {r for g in groups
        for r in target_relations(target, g.get('answer_bindings', []), context)}
        for target in answer_targets_required)
    plan_profile = ({**profile, 'required_evidence_types': [], 'required_domains': []}
                    if answer_targets_required else profile)
    planned = (_contract_plan(groups, plan_profile, ranking, k, conflicts, context)
               if not answer_targets_required or has_opposition else [])
    planned_refs = {(g['claim_id'], g['claim_version']) for g in planned}
    chosen, allocations, rejected = [], [], []
    required_types = set(profile["required_evidence_types"])
    required_answers = set(profile.get('required_answer_targets', []))
    required_domains = set(profile.get("required_domains", profile["primary_domains"]))
    types, covered_domains, covered_answers, covered_directions = set(), set(), set(), set()
    from .support import target_relations
    from .topics import answer_targets

    def answer_directions(group):
        return {(target, relation) for target in required_answers
                for relation in target_relations(target, group.get('answer_bindings', []), context)}
    # Keep the ordinary purpose/rank selection until the remaining concrete
    # answers cannot fit in the fixed supplemental budget. This avoids using
    # the first six spans entirely on generic purposes when nine are needed
    # for distinct, already reviewed answers. Unavailable answers cannot crowd
    # out usable content, and the second pass still has its original K limit.
    reserved_budget = profile.get('reserved_answer_span_budget')
    available_answers = {target for g in groups if not claim_conflicts(g, conflicts)
                         for target in answer_targets(g.get('answer_bindings', []), context)}
    if profile.get('bounded_missing_uses'):
        groups = [g for g in groups if set(g['evidence_types']) & required_types
                  or answer_targets(g.get('answer_bindings', []), context) & required_answers]
    while groups:
        prioritize_answers = reserved_budget is None or not _answers_fit_budget(
            [g for g in groups if not claim_conflicts(g, conflicts)],
            (required_answers & available_answers) - covered_answers, context, reserved_budget)
        groups.sort(key=lambda g: (
            # An explicit dispute only limits its exact claim or required
            # premise. Preserve independent usable groups before allocating
            # space to disputed explanations in either bounded pass.
            bool(claim_conflicts(g, conflicts)),
            (g['claim_id'], g['claim_version']) not in planned_refs,
            not bool(has_opposition and answer_directions(g) - covered_directions),
            not bool(prioritize_answers and answer_targets(g.get('answer_bindings', []), context)
                     & (required_answers - covered_answers)),
            not (set(g["evidence_types"]) & (required_types - types)
                 or set(g["domains"]) & (required_domains - covered_domains)),
            min(ranks[s] for s in g["direct_evidence_span_ids"] if s in ranks),
            g["claim_id"], g["claim_version"]))
        group = groups.pop(0)
        missing = [s for s in group["evidence_span_ids"] if s not in chosen]
        if len(chosen) + len(missing) > k:
            rejected.append({"claim_id": group["claim_id"], "claim_version": group["claim_version"],
                             "reason": "complete_group_exceeds_remaining_span_budget"})
            continue
        if not all(_still_current(w, by_id[s], context) for s in group["evidence_span_ids"]):
            continue
        missing.sort(key=lambda s: (ranks.get(s, len(ranking)), s))
        chosen.extend(missing)
        types.update(group["evidence_types"])
        covered_domains.update(group["domains"])
        disputed = bool(claim_conflicts(group, conflicts))
        if not disputed:
            covered_answers.update(answer_targets(group.get('answer_bindings', []), context))
            covered_directions.update(answer_directions(group))
        allocations.append({**{key: group[key] for key in ("claim_id", "claim_version", "evidence_span_ids", "required_claim_refs")},
                            "locally_conflicted": disputed})
    for identity in ranking:
        if len(chosen) >= k:
            break
        if identity not in chosen:
            chosen.append(identity)
    return chosen, {"strategy": "rank_anchored_complete_reviewed_groups", "span_budget": k,
        "conflict_priority_version": "exact-claim-and-required-premise-1",
        "selected_span_count": len(chosen), "groups": allocations, "rejected_groups": rejected,
        "dependency_expansion_ids": [s for s in chosen if s not in ranks]}


def _still_current(w, candidate, context):
    """A remote ranking call may outlive a concurrent source/claim revocation."""
    from .core import _claim
    span = w.lib.span(candidate['span_id'], include_metadata=False)
    if not span or not w.lib.eligible(span, 'fulltext')[0]:
        return False
    if source_rights.usage_rejection(json.loads(span['rights_json']), context.get('usage_scope', 'local_noncommercial')):
        return False
    if not candidate['claim_refs']:
        return True
    for reference in candidate['claim_refs']:
        try:
            claim, _, _ = _claim(w, {'claim_id': reference['claim_id'], 'version': reference['claim_version']})
            if context_match(claim.get('conditions', []), context)[0]:
                return True
        except ValueError:
            pass
    return False


def _evidence_gaps(w, metric_id, profile, context, claims, excluded, release, missing_types, missing_context):
    """Structured unmet knowledge requirements, separate from personal records.

    Attribute a scope/rights failure only through a reviewed edge for this exact
    metric and frozen release. Unrelated excluded reading cannot explain a gap.
    No source prose, new retrieval or application authority is introduced.
    """
    known = set(claims) | {(e.get('claim_id'), e.get('claim_version')) for e in excluded if e.get('claim_id')}
    rejected = {}
    for item in excluded:
        if item.get('claim_id'):
            rejected.setdefault((item['claim_id'], item.get('claim_version')), []).append(item['reason'])
    allowed = release.get('edge_ids')
    gaps = []
    for row in w.lib.theories.execute("SELECT * FROM knowledge_evidence_edge "
            "WHERE from_type='claim' AND to_type='metric' AND to_id=? AND to_version=? ORDER BY edge_id",
            (metric_id, domains.profile_version(metric_id))):
        ref = row['from_id'], row['from_version']
        if ref not in known or allowed is not None and row['edge_id'] not in allowed:
            continue
        edge = json.loads(row['payload_json'])
        if not (edge.get('application_review') or {}).get('application_checked'):
            continue
        unmet_types = sorted(set(edge.get('evidence_types', [])) & set(missing_types))
        stored = w.lib.theories.execute('SELECT payload_json FROM source_claim WHERE claim_id=? AND version=?', ref).fetchone()
        conditions = json.loads(stored[0]).get('conditions', []) if stored else []
        mismatch = None
        for required in (conditions, edge.get('applicability', {})):
            matched, reason = context_match(required, context)
            if not matched:
                mismatch = required, reason
                break
        identity = {'claim_id': ref[0], 'version': ref[1]}
        if mismatch:
            required, reason = mismatch
            prefix, _, field = reason.partition(':')
            if not unmet_types and field not in missing_context:
                continue
            gaps.append({'kind': 'applicability_mismatch' if prefix == 'scope_mismatch' else 'missing_context',
                'field': field, 'reason': reason, 'required_context': required,
                'claim_ref': identity, 'evidence_types': unmet_types, 'edge_ref': row['edge_id']})
            continue
        # A rejected duplicate definition cannot explain an unmet method. Only
        # the still-missing uses of this exact reviewed edge can cause a gap.
        if not unmet_types:
            continue
        for reason in rejected.get(ref, []):
            if reason in {'noncommercial_scope_required', 'usage_scope_not_cleared', 'rights_not_cleared',
                          'legacy_jats_scope_review_required'}:
                gaps.append({'kind': 'usage_rights', 'reason': reason,
                    'claim_ref': identity, 'edge_ref': row['edge_id'], 'usage_scope': context.get('usage_scope', 'local_noncommercial'),
                    'evidence_types': unmet_types})
            elif reason in {'claim_missing_or_not_current', 'withdrawn', 'corrected_pending_review',
                            'parser_superseded_requires_explicit_claim_review'}:
                gaps.append({'kind': 'reviewed_source_state', 'reason': reason,
                    'claim_ref': identity, 'edge_ref': row['edge_id'], 'evidence_types': unmet_types})
    gaps += [{'kind': 'missing_evidence_type', 'evidence_type': value,
              'reason': 'no_selected_applicable_complete_reviewed_group'} for value in missing_types]
    gaps += [{'kind': 'missing_context', 'field': value, 'reason': 'missing_applicability_context'} for value in missing_context]
    return list({dumps(gap): gap for gap in gaps}.values())


def _retrieve_for_metric(w, metric_id, analysis_task, metric_result, context=None, release_id=None, *,
                        mode="hybrid_rerank", k=6, services=None, query_form=None, candidate_scope="all",
                        purpose_needs=None, answer_needs=None, answer_priorities=None, computed_question=None):
    from healthzip.science.contracts import validate_result

    from .topics import TOPICS
    from .topics import profile as topic_profile
    question_only = metric_result is None and metric_id in TOPICS
    config = domains.configuration(include_observations=True)
    if question_only:
        config["profiles"][metric_id] = topic_profile(metric_id)
    if metric_id not in config["profiles"] or analysis_task not in {"explain_metric", *config["functions"]}:
        raise ValueError("unknown_fixed_metric_or_analysis_task")
    if not question_only:
        if not isinstance(metric_result, dict) or metric_result.get("metric_id") != metric_id:
            raise ValueError("matching_computed_metric_result_required")
        validate_result(metric_result)
    if mode not in MODES or type(k) is not int or not 1 <= k <= 20:
        raise ValueError("invalid_retrieval_mode_or_budget")
    if not isinstance(candidate_scope, str) or candidate_scope not in CANDIDATE_SCOPES:
        raise ValueError("unknown_metric_candidate_scope")
    profile = config["profiles"][metric_id]
    from .topics import ANSWER_NEEDS, ANSWER_NEEDS_VERSION
    if answer_priorities is not None:
        if (not question_only or not answer_priorities or answer_needs is not None
                or any(key not in ANSWER_NEEDS or metric_id not in ANSWER_NEEDS[key]['topics']
                       for key in answer_priorities)):
            raise ValueError('invalid_public_topic_answer_priorities')
        from .support import target_key
        profile = {**profile, 'reserved_answer_span_budget': min(k, 6),
                   'required_answer_targets': [target_key(ANSWER_NEEDS[key]['target_claim']) for key in answer_priorities]}
    if answer_needs is not None:
        if (not question_only or not answer_needs or any(key not in ANSWER_NEEDS
                or metric_id not in ANSWER_NEEDS[key]['topics'] for key in answer_needs)):
            raise ValueError('invalid_public_topic_answer_needs')
        from .support import target_key
        profile = {**profile, 'bounded_missing_uses': True,
                   'required_evidence_types': list(purpose_needs or []),
                   'required_answer_targets': [target_key(ANSWER_NEEDS[key]['target_claim']) for key in answer_needs]}
    if purpose_needs is not None:
        if (not question_only or not purpose_needs
                or not set(purpose_needs) <= set(topic_profile(metric_id)['required_evidence_types'])):
            raise ValueError('invalid_public_question_purpose_needs')
        # This is a display need, not a change to the frozen reviewed-use profile.
        profile = {**profile, 'required_evidence_types': list(purpose_needs), 'bounded_missing_uses': True}
    method_types = domains.method_evidence_types(metric_id) if not question_only else set()
    if method_types:
        profile = {**profile, 'required_evidence_types': sorted(set(profile['required_evidence_types']) | method_types)}
    profile_version = domains.profile_version(metric_id)
    if analysis_task != "explain_metric" and analysis_task not in profile["analysis_functions"]:
        raise ValueError("metric_not_declared_for_analysis_function")
    context = evidence_context(metric_id, metric_result, context, computed_question)
    if computed_question is not None and release_id is not None:
        from healthzip.analytics.question_context import EVIDENCE_CONTEXT_VERSION
        row = w.lib.sources.execute('SELECT manifest_json FROM index_release WHERE release_id=?',
                                    (release_id,)).fetchone()
        if not row or json.loads(row[0]).get('question_evidence_context_version') != EVIDENCE_CONTEXT_VERSION:
            raise ValueError('frozen_question_evidence_context_changed')
    requested = list(dict.fromkeys(profile["primary_domains"] + profile["secondary_domains"]))
    query, query_identity = query_forms.select(metric_id, analysis_task, config, form=query_form)
    if answer_needs:
        query += ' ' + ' '.join(ANSWER_NEEDS[key]['query'] for key in sorted(answer_needs))
    from .health_facts import public_method_needs
    needs = public_method_needs(metric_result) if metric_result and release_id is None else []
    if needs:
        query += " Method scope: " + "; ".join(needs) + "."
    query_key = [metric_id, analysis_task, profile_version, release_id]
    if needs:
        query_key.append({"health_method_needs_version": "1", "needs": needs})
    if query_form is not None:
        query_key.append(query_identity)
    if candidate_scope != 'all':
        query_key.append({'candidate_scope': candidate_scope, 'version': CANDIDATE_SCOPE_VERSION})
    if purpose_needs is not None:
        query_key.append({'purpose_needs': sorted(purpose_needs), 'version': 'bounded-topic-use-1'})
    if answer_needs:
        query_key.append({'answer_needs': sorted(answer_needs), 'version': ANSWER_NEEDS_VERSION})
    if answer_priorities:
        query_key.append({'answer_priorities': sorted(answer_priorities), 'version': ANSWER_NEEDS_VERSION,
                          'allocation_version': 'reserve-one-local-pass-1'})
    result = {"query_id": digest(dumps(query_key).encode()),
        "task_id": analysis_task, "metric_id": metric_id, "requested_domains": requested, "retrieved_domains": [],
        "matched_claims": [], "evidence_spans": [], "applicability": [], "source_metadata": [], "limitations": [],
        "conflicts": [], "evidence_gaps": [], "capability_permissions": {"source_explanation": False, "candidate": False,
            "candidate_authority": "existing_application_rule_service_only"},
        "retrieval_audit": {"version": RETRIEVAL_VERSION, "profile_version": profile_version,
            "rights_usage_policy_version": source_rights.USAGE_POLICY_VERSION,
            "metric_evidence_context_version": METRIC_EVIDENCE_CONTEXT_VERSION,
            "question_evidence_context_version": context.get('question_evidence', {}).get('version'),
            "query_form": query_identity,
            "candidate_scope": candidate_scope,
            "candidate_scope_version": CANDIDATE_SCOPE_VERSION if candidate_scope != 'all' else None,
            "requested_mode": mode, "requested_k": k, "network_payload": "static_metric_task_and_eligible_public_evidence_only",
            "personal_metric_values_sent": False, "private_context_sent": False, "retrieval_degraded": False}}
    audit = result["retrieval_audit"]
    if answer_priorities:
        audit['answer_allocation'] = {'version': 'reserve-one-local-pass-1', 'ids': list(answer_priorities),
                                     'reserved_supplemental_span_budget': min(k, 6), 'extra_remote_calls': 0}
    if answer_needs:
        audit['answer_needs'] = {'version': ANSWER_NEEDS_VERSION,
            'reason': 'missing_reviewed_answer_target', 'questions': [ANSWER_NEEDS[key]['question'] for key in answer_needs],
            'ids': list(answer_needs), 'query_sha256': digest(query.encode())}
    if profile["retrieval_profile"] == "deterministic_no_rag":
        result["status"] = "not_required_deterministic_computation"
        return _record_audit(w, result)
    if context.get("requested_other_user") and context.get("requested_other_user") != context.get("user_id"):
        result.update(status="insufficient_evidence", limitations=["tenant_isolation_required"],
            evidence_gaps=[{"kind": "access_scope", "reason": "tenant_isolation_required"}])
        return _record_audit(w, result)
    if query_form is not None and release_id is not None:
        if _release(w, release_id)[2].get('query_forms_sha256') != query_identity['registry_sha256']:
            raise ValueError('frozen_release_does_not_pin_query_forms')
    if candidate_scope != 'all' and release_id is not None:
        if _release(w, release_id)[2].get('candidate_scope_version') != CANDIDATE_SCOPE_VERSION:
            raise ValueError('frozen_release_does_not_pin_candidate_scope')
    candidates, claims, excluded, release = eligible_candidates(w, requested, context, release_id,
        reviewed_only=candidate_scope == 'reviewed_metric')
    if candidate_scope == 'reviewed_metric':
        # Derive the universe from current, applicable, fully reviewed metric
        # links and their explicit prerequisites. No query/Gold-specific IDs or
        # ranking exceptions; background reading keeps its separate scope.
        groups, scope_conflicts = _metric_claims(w, metric_id, claims,
            {c['span_id']: c for c in candidates}, context, release.get('edge_ids'))
        scoped_ids = {sid for group in groups for sid in group['evidence_span_ids']}
        audit['metric_candidate_scope'] = {
            'count_domain': 'currently_applicable_claim_spans',
            'query_plan': 'reviewed_claim_prefilter-1.6.0',
            'eligible_domain_candidates': len(candidates),
            'background_candidates_excluded': sum(c['span_id'] not in scoped_ids for c in candidates),
            'complete_group_refs': [{key: group[key] for key in
                ('claim_id', 'claim_version', 'evidence_span_ids', 'required_claim_refs', 'evidence_types', 'answer_bindings')} for group in groups]}
        candidates = [c for c in candidates if c['span_id'] in scoped_ids]
        result['conflicts'] = scope_conflicts
    audit.update(excluded=excluded, release=release, eligible_candidate_count=len(candidates))
    audit['candidate_ids_sha256'] = digest(dumps([c['candidate_id'] for c in candidates]).encode())
    if not candidates:
        reason = 'no_complete_reviewed_metric_group' if candidate_scope == 'reviewed_metric' else 'no_current_eligible_domain_evidence'
        result.update(status="insufficient_evidence", limitations=[reason])
        if result['conflicts']:
            result['limitations'].append('explicit_conflicting_claims_require_resolution')
        missing_context = [field for field in profile['applicability_context']
            if not context_match([{'field': field, 'op': 'present', 'origin': 'product_scope'}], context)[0]]
        result['evidence_gaps'] = _evidence_gaps(w, metric_id, profile, context, claims, excluded, release,
            sorted(set(profile['required_evidence_types']) | method_types), missing_context)
        return _record_audit(w, result)
    lexical = _lexical(query, candidates)
    if question_only and len(lexical) < min(k, len(candidates)):
        # Eligible candidates were already limited to reviewed topic uses.
        # Only supplement gaps with higher-level comparison vocabulary.
        background = _lexical('measurement method comparison change score error important missing observation', candidates)
        initial = set(lexical)
        extra = [identity for identity in background if identity not in initial]
        lexical.extend(extra)
        audit['upper_level_method_fallback'] = {'direct_matches': len(initial), 'added_candidates': len(extra)}
    dense, reasons = [], []
    embedding = reranker = None
    if mode != 'lexical':
        try:
            embedding, reranker = services or load_services(w.root)
        except (ValueError, OSError, TypeError):
            reasons.append("model_configuration_invalid")
    if mode != "lexical":
        try:
            if embedding is None:
                raise ModelUnavailable("embedding_unavailable")
            dense, missing = _dense(w, embedding, query, candidates)
            audit['dense_structural_projections'] = [c['dense_projection'] for c in candidates if 'dense_projection' in c]
            if missing:
                reasons.append("dense_index_incomplete:" + str(missing))
        except ModelUnavailable as exc:
            reasons.append(str(exc))
    if mode == "lexical":
        fused = lexical
    elif mode == "dense" and dense:
        fused = dense
    else:
        fused = reciprocal_rank_fusion([lexical, dense], constant=config["fusion"]["rrf_constant"])
    by_id = {c["candidate_id"]: c for c in candidates}
    budget = config["fusion"]["candidate_budget"]
    final = fused[:budget]
    if not question_only:
        # Exact reviewed metric edges provide a local recall route when wording
        # or a background-heavy top-twenty list hides an applicable group.
        # Keep the candidate universe, K, model calls and candidate budget fixed.
        groups, group_conflicts = _metric_claims(w, metric_id, claims, by_id, context, release.get('edge_ids'))
        planned = _contract_plan(groups, profile, fused, k, group_conflicts, context)
        planned_spans = {sid for g in planned for sid in g['evidence_span_ids']}
        planned_refs = {(g['claim_id'], g['claim_version']) for g in planned}
        source_ranks = {identity: rank for rank, identity in enumerate(fused)}
        # The minimal type/domain contract is not the whole answer. Preserve
        # other reviewed parts for this same metric before filling with generic
        # background; complete groups and the original K remain mandatory.
        for group in sorted(groups, key=lambda g: (
                min(source_ranks.get(s, len(fused)) for s in g['direct_evidence_span_ids']),
                g['claim_id'], g['claim_version'])):
            expanded = planned_spans | set(group['evidence_span_ids'])
            ref = group['claim_id'], group['claim_version']
            if ref not in planned_refs and len(expanded) <= k and not claim_conflicts(group, group_conflicts):
                planned.append(group)
                planned_refs.add(ref)
                planned_spans = expanded
        anchors, planned_anchors = [], []
        ranks = {identity: rank for rank, identity in enumerate(fused)}
        for group in planned:
            anchor = min(group['direct_evidence_span_ids'], key=lambda x: (ranks.get(x, len(fused)), x))
            if anchor not in planned_anchors:
                planned_anchors.append(anchor)
            if not set(group['direct_evidence_span_ids']) & set(final) and anchor not in anchors:
                anchors.append(anchor)
        if anchors:
            final = [*planned_anchors, *[x for x in final if x not in planned_anchors]][:budget]
        audit['binding_recall'] = {'strategy': 'exact_reviewed_metric_contract_within_existing_budget',
            'candidate_budget': budget, 'added_anchor_ids': anchors, 'external_model_calls': 0,
            'planned_claim_refs': [{'claim_id': g['claim_id'], 'claim_version': g['claim_version']} for g in planned]}
    if question_only and profile.get('required_answer_targets'):
        from .support import target_relations
        direction_groups, direction_conflicts = _metric_claims(w, metric_id, claims, by_id, context, release.get('edge_ids'))
        opposed_targets = [target for target in profile['required_answer_targets']
            if {'supports', 'refutes'} <= {r for g in direction_groups
                for r in target_relations(target, g.get('answer_bindings', []), context)}]
        if opposed_targets:
            plan = _contract_plan(direction_groups, {**profile, 'required_evidence_types': [],
                'required_domains': [], 'required_answer_targets': opposed_targets}, fused, k, direction_conflicts, context)
            direction_anchors = []
            ranks = {identity: rank for rank, identity in enumerate(fused)}
            for group in plan:
                anchor = min(group['direct_evidence_span_ids'], key=lambda x: (ranks.get(x, len(fused)), x))
                if anchor not in direction_anchors:
                    direction_anchors.append(anchor)
            added = [x for x in direction_anchors if x not in final]
            if added:
                final = [*direction_anchors, *[x for x in final if x not in direction_anchors]][:budget]
            audit['direction_recall'] = {'candidate_budget': budget, 'added_anchor_ids': added,
                'strategy': 'opposite_exact_scoped_reviewed_bindings', 'extra_remote_calls': 0}
    if question_only and (purpose_needs or answer_needs):
        # Explicit reviewed topic bindings are a separate bounded recall path.
        # Do not let missing query words hide an already reviewed action group.
        groups, _ = _metric_claims(w, metric_id, claims, by_id, context, release.get('edge_ids'))
        from .topics import answer_targets
        relevant = [g for g in groups if set(g['evidence_types']) & set(purpose_needs or [])
                    or answer_targets(g.get('answer_bindings', []), context) & set(profile.get('required_answer_targets', []))]
        added = []
        for group in sorted(relevant, key=lambda g: (g['claim_id'], g['claim_version'])):
            if set(group['direct_evidence_span_ids']) & set(final):
                continue
            anchor = sorted(group['direct_evidence_span_ids'])[0]
            if len(added) >= k:
                break
            final.append(anchor)
            added.append(anchor)
        audit['purpose_recall'] = {'reason': 'missing_requested_public_question_use',
            'requested_purposes': sorted(purpose_needs or []), 'requested_answer_needs': sorted(answer_needs or []), 'extra_anchor_budget': k,
            'added_anchor_ids': added, 'authority': 'exact_current_reviewed_topic_binding'}
    reranked_ids = []
    if mode == "hybrid_rerank" and final:
        try:
            if reranker is None:
                raise ModelUnavailable("reranker_unavailable")
            budget_audit = {}
            audit['reranker_context_budget'] = budget_audit
            ordered, budget_audit = rerank_windows(reranker, query, [by_id[i] for i in final],
                is_current=lambda candidate: _still_current(w, candidate, context), audit=budget_audit)
            unranked = set(budget_audit['unranked_ids'])
            reranked_ids = [i for i in ordered if i not in unranked]
            final = ordered
            if unranked:
                reasons.append('reranker_input_budget:' + str(len(unranked)))
        except ModelUnavailable as exc:
            reasons.append(str(exc))
    ranks = [{identity: rank for rank, identity in enumerate(ranking, 1)} for ranking in (lexical, dense, fused, reranked_ids)]
    selected_ids, audit['evidence_selection'] = _select_evidence(w, metric_id, profile, claims, by_id, final,
        context, k, release.get('edge_ids'))
    chosen = []
    for identity in selected_ids:
        candidate = dict(by_id[identity])
        if not _still_current(w, candidate, context):
            excluded.append({'span_id': identity, 'reason': 'invalidated_after_candidate_filter'})
            continue
        candidate.update({key: ranking.get(identity) for key, ranking in zip(("lexical_rank", "dense_rank", "fusion_rank", "reranker_rank"), ranks)})
        candidate["retrieval_method"] = mode if not reasons else "degraded_" + mode
        candidate["exclusion_reason"] = None
        siblings = [c for c in candidates if c['parent_section_id'] == candidate['parent_section_id']]
        offset = next(i for i, c in enumerate(siblings) if c['span_id'] == identity)
        candidate['parent_context'] = [{key: c[key] for key in ('span_id', 'locator', 'content')}
            for c in siblings[max(0, offset-1):offset+2]
            if c['span_id'] != identity and _still_current(w, c, context)]
        candidate['parent_context_authority'] = 'reading_context_only_not_additional_reviewed_claims'
        chosen.append(candidate)
    matched, conflicts = _metric_claims(w, metric_id, claims, {c["span_id"]: c for c in chosen}, context, release.get('edge_ids'))
    result.update(matched_claims=matched, evidence_spans=chosen, conflicts=conflicts,
        retrieved_domains=sorted({d for c in chosen for d in c["domains"]}),
        applicability=[{"span_id": c["span_id"], **c["applicability"]} for c in chosen],
        source_metadata=[{"source_id": c["source_id"], "source_version": c["source_version"], **c["source_metadata"]} for c in chosen])
    if not matched:
        result["limitations"].append("retrieved_original_text_does_not_replace_reviewed_metric_claim_binding")
    if conflicts:
        result["limitations"].append("explicit_conflicting_claims_require_resolution")
    reviewed_domains = {d for claim in matched for d in claim["domains"]}
    missing_domains = sorted(set(profile.get("required_domains", profile["primary_domains"])) - reviewed_domains)
    covered_types = {t for claim in matched for t in claim["evidence_types"]}
    missing_types = sorted(set(profile["required_evidence_types"]) - covered_types)
    missing_context = [key for key in profile["applicability_context"]
                       if not context_match([{ "field": key, "op": "present", "origin": "product_scope"}], context)[0]]
    result["limitations"] += (["missing_required_domain:" + d for d in missing_domains]
                              + ["missing_evidence_type:" + t for t in missing_types]
                              + ["missing_applicability_context:" + key for key in missing_context])
    # Repeated-measurement error has an existing, stronger science contract.
    # A definition of measured 1RM plus population repetition variation does not
    # describe TE/SEM. Preserve those general source parts without silently
    # promoting their broad evidence-type labels into the method's authority.
    missing_method_types = sorted(method_types - covered_types)
    result['limitations'] += ['missing_method_evidence_type:' + t for t in missing_method_types]
    audit['computed_method_contract'] = {'version': 'science-input-method-evidence-1',
        'required_evidence_types': sorted(method_types), 'basis': 'canonical_science_input_fields'}
    supported = bool(matched) and not (conflicts or missing_domains or missing_types or missing_context or missing_method_types)
    result["status"] = "evidence_context_supported" if supported else "insufficient_evidence"
    result["capability_permissions"]["source_explanation"] = supported
    if not supported:
        result['evidence_gaps'] = _evidence_gaps(w, metric_id, profile, context, claims, excluded, release,
                                                sorted(set(missing_types) | set(missing_method_types)), missing_context)
        if conflicts:
            result['evidence_gaps'].append({'kind': 'conflicting_evidence',
                'reason': 'explicit_conflicting_claims_require_resolution'})
    audit.update(retrieval_degraded=bool(reasons), degradation_reasons=reasons,
        lexical_candidates=len(lexical), dense_candidates=len(dense), fusion_candidates=len(fused),
        reranked_candidates=len(reranked_ids),
        models={"embedding": embedding.config.identity if embedding else None,
                "reranker": reranker.config.identity if reranker else None},
        conflict_screen_scope="explicit_reviewed_edges_across_all_eligible_claims_before_display_budget",
        automatic_source_prose_contradiction_detection=False)
    # An audit contains hashes and ranks only, never raw health context or source prose.
    audit["ranking_sha256"] = digest(dumps([{key: c.get(key) for key in ("span_id", "lexical_rank", "dense_rank", "fusion_rank", "reranker_rank")} for c in chosen]).encode())
    return _record_audit(w, result)



_RETRIEVAL_CACHE = OrderedDict()
_RETRIEVAL_CACHE_LOCK = threading.Lock()
_APPLICABILITY_FIELDS = OrderedDict()
_RETRIEVAL_CACHE_LIMIT = 64
_RETRIEVAL_CACHE_TTL = 300


def _applicability_identity(w, context, metric_id, metric_result, authority):
    """Only fields actually consulted by rights/claim/edge gates affect retrieval.

    Values are hashed into an opaque key, never persisted in public audit. This
    allows a new date window to reuse public evidence when its method is unchanged.
    """
    from .applicability import lookup
    field_key = digest(dumps([authority, metric_id]).encode())
    with _RETRIEVAL_CACHE_LOCK:
        fields = _APPLICABILITY_FIELDS.get(field_key)
    if fields is None:
        fields = set(domains.configuration(include_observations=True)['profiles'][metric_id]['applicability_context'])
        fields.update(('usage_scope', 'corpus_roles', 'requested_other_user', 'user_id'))
        for row in w.lib.theories.execute('SELECT payload_json FROM source_claim'):
            conditions = json.loads(row[0]).get('conditions', [])
            fields.update(c['field'] for c in conditions if isinstance(c, dict) and c.get('field'))
            if isinstance(conditions, dict):
                fields.update(conditions)
        for row in w.lib.theories.execute('SELECT payload_json FROM knowledge_evidence_edge'):
            fields.update(json.loads(row[0]).get('applicability', {}))
        with _RETRIEVAL_CACHE_LOCK:
            _APPLICABILITY_FIELDS[field_key] = fields
            while len(_APPLICABILITY_FIELDS) > _RETRIEVAL_CACHE_LIMIT:
                _APPLICABILITY_FIELDS.popitem(last=False)
    projected = {field: lookup(context, field) for field in fields}
    projected['direct_rir_only'] = _direct_rir_only(metric_id, metric_result['value'])
    return digest(dumps(projected).encode())


def retrieve_for_metric(w, metric_id, analysis_task, metric_result, context=None, release_id=None, *,
                        mode="hybrid_rerank", k=6, services=None, query_form=None, candidate_scope="all"):
    from healthzip.science.contracts import validate_result

    from .health_facts import public_method_needs
    from .revisions import knowledge_authority_clock, prepare_retrieval_revisions

    # Invalid input must never hit an earlier valid answer, even if the private
    # value itself is intentionally absent from a public-method cache key.
    validate_result(metric_result)
    if metric_result.get('metric_id') != metric_id:
        raise ValueError('matching_computed_metric_result_required')
    config = domains.configuration(include_observations=True)
    if metric_id not in config['profiles']:
        raise ValueError('unknown_fixed_metric_or_analysis_task')
    prepare_retrieval_revisions(w)
    before = knowledge_authority_clock(w.root)
    # UI/workflow local retrieval uses lexical mode. Remote hybrid paths retain
    # their existing versioned vector cache and permission-first call ordering.
    if mode != 'lexical':
        return _retrieve_for_metric(w, metric_id, analysis_task, metric_result, context, release_id,
            mode=mode, k=k, services=services, query_form=query_form, candidate_scope=candidate_scope)
    key = digest(dumps([before, w.environment_kind, metric_id, analysis_task, release_id,
        mode, k, query_form, candidate_scope, RETRIEVAL_VERSION,
        _applicability_identity(w, context or {}, metric_id, metric_result, before),
        public_method_needs(metric_result) if release_id is None else [],
        digest(dumps(config).encode()), query_forms.identity()]).encode())
    # A transaction may have uncommitted revocations not visible to a read-only
    # connection. Those calls use their own current connection and skip caching.
    cacheable = not (w.lib.sources.in_transaction or w.lib.theories.in_transaction)
    with _RETRIEVAL_CACHE_LOCK:
        entry = _RETRIEVAL_CACHE.get(key) if cacheable else None
        if entry and time.monotonic() - entry[0] < _RETRIEVAL_CACHE_TTL:
            result = copy.deepcopy(entry[1])
            _RETRIEVAL_CACHE.move_to_end(key)
        else:
            result = None
    if result is not None and knowledge_authority_clock(w.root) == before:
        result['retrieval_audit'].update(cache_hit=True, cache_version='public-method-retrieval-1')
        return _record_audit(w, result)
    result = _retrieve_for_metric(w, metric_id, analysis_task, metric_result, context, release_id,
        mode=mode, k=k, services=services, query_form=query_form, candidate_scope=candidate_scope)
    result['retrieval_audit'].update(cache_hit=False, cache_version='public-method-retrieval-1')
    # Recheck after ranking/remote calls. Old work cannot populate a current key.
    if cacheable and knowledge_authority_clock(w.root) == before:
        with _RETRIEVAL_CACHE_LOCK:
            _RETRIEVAL_CACHE[key] = (time.monotonic(), copy.deepcopy(result))
            while len(_RETRIEVAL_CACHE) > _RETRIEVAL_CACHE_LIMIT:
                _RETRIEVAL_CACHE.popitem(last=False)
    return result


def _record_audit(w, result):
    """Persist only public IDs, ranks and fixed codes, including abstentions."""
    from uuid import uuid4
    audit = result["retrieval_audit"]
    audit["audit_id"] = uuid4().hex
    audit["status"] = result["status"]
    audit["rankings"] = [{key: c.get(key) for key in (
        "span_id", "source_id", "source_version", "lexical_rank", "dense_rank", "fusion_rank", "reranker_rank")}
        for c in result["evidence_spans"]]
    with atomic(w.lib.sources) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS metric_retrieval_audit(
          audit_id TEXT PRIMARY KEY,query_id TEXT NOT NULL,metric_id TEXT NOT NULL,
          task_id TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL)""")
        conn.execute("INSERT INTO metric_retrieval_audit VALUES(?,?,?,?,?,?)", (
            audit["audit_id"], result["query_id"], result["metric_id"], result["task_id"], dumps(audit), now()))
    return result


def freeze_index(w, release_id):
    from healthzip.analytics.question_context import EVIDENCE_CONTEXT_VERSION

    domains.ensure_schema(w)
    vector_index.ensure_schema(w)
    units = [r for r in vector_index.current_units(w)
             if (span := w.lib.span(r['span_id'], include_metadata=False)) and w.lib.eligible(span, 'fulltext')[0]]
    span_ids = [row['span_id'] for row in units]
    manifest = {"schema": "metric-index-release-1.5.0", "span_ids": span_ids,
        "profile_version": domains.configuration()["schema_version"],
        "profile_sha256": digest(dumps(domains.configuration()).encode()),
        "query_forms_sha256": query_forms.identity(),
        "candidate_scope_version": CANDIDATE_SCOPE_VERSION,
        "metric_evidence_context_version": METRIC_EVIDENCE_CONTEXT_VERSION,
        "question_evidence_context_version": EVIDENCE_CONTEXT_VERSION,
        "claim_refs": [dict(r) for r in w.lib.theories.execute("SELECT claim_id,version FROM source_claim WHERE status='verified' ORDER BY claim_id,version")],
        "edge_ids": [r[0] for r in w.lib.theories.execute("SELECT edge_id FROM knowledge_evidence_edge ORDER BY edge_id")],
        "unit_assignments": {r['span_id']: vector_index.unit_assignment(w, r) for r in units}}
    projections = {}
    for identity in span_ids:
        span = w.lib.span(identity, include_metadata=False)
        if span['kind'] == 'table' and (projection := table_projection.current(w, span)):
            projections[identity] = projection['projection_set_id']
    if projections:
        manifest['projection_set_ids'] = projections
    observations = set(domains.observation_configuration()['profiles'])
    if any(r[0] in observations for r in w.lib.theories.execute("SELECT to_id FROM knowledge_evidence_edge WHERE to_type='metric'")):
        manifest['observation_profile_sha256'] = digest(dumps(domains.observation_configuration()).encode())
    serialized = dumps(manifest)
    old = w.lib.sources.execute("SELECT manifest_json FROM index_release WHERE release_id=?", (release_id,)).fetchone()
    if old and old[0] != serialized:
        raise ValueError("immutable_index_release_conflict")
    with atomic(w.lib.sources):
        w.lib.sources.execute("INSERT OR IGNORE INTO index_release VALUES(?,?,?,?)", (release_id, serialized, digest(serialized.encode()), now()))
    return {"release_id": release_id, "sha256": digest(serialized.encode()), "span_count": len(span_ids)}
