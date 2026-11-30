"""Read-time rights projection, independent of frozen bytes and scientific state.

Historical scientific withdrawals annotate the original interpretation. A
current refusal of source-text use hides only the retained source excerpt in
the reading projection. Personal facts, original objects, hashes and ordinary
report prose are never rewritten by this helper.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .rights import usage_rejection

METADATA = {'span_id', 'source_id', 'source_version', 'version_id', 'kind',
            'section_path', 'locator', 'text_hash', 'input_content_hash',
            'evidence_role', 'rights_status'}
RAW_FIELDS = {'content', 'text', 'raw_xml', 'structured', 'structured_json'}


def frozen_reading_projection(value, *, root='.local/knowledge', resolve_span=None,
                              usage_scope='local_noncommercial'):
    """Return a detached reading value plus an all-excerpts permission decision.

    ``resolve_span`` may resolve a frozen-object reference in an
    ``evidence_spans`` array. Audit bundles already contain the exact inline
    objects and need no resolver. For a blocked audit, retain its original bytes
    internally and withhold the download; do not label a projected bundle as the
    original immutable audit. Cached downloads must recheck on every display.
    """
    if (resolve_span is None and isinstance(value, dict)
            and isinstance(value.get('content_objects'), dict)):
        objects = value['content_objects']
        def resolve_span(ref):
            return objects[ref['$frozen_object']]
    conn, failure, checked, blocked, memo = None, None, set(), {}, {}
    path = Path(root) / 'sources.sqlite3'
    if path.is_file():
        try:
            conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
            conn.row_factory = sqlite3.Row
        except (OSError, sqlite3.Error):
            failure = 'current_source_rights_unavailable'
    else:
        failure = 'current_source_rights_unavailable'

    def rights(span):
        sid = span['span_id']
        identity = sid, span.get('source_id'), span.get('source_version') or span.get('version_id')
        if identity in memo:
            return memo[identity]
        checked.add(sid)
        reason = failure
        if conn is not None:
            try:
                row = conn.execute('SELECT s.version_id,s.scope_rights_json,v.source_id,v.rights_json '
                    'FROM span s JOIN version v ON s.version_id=v.version_id WHERE s.span_id=?', (sid,)).fetchone()
                if row is None:
                    reason = 'current_source_rights_not_found'
                elif (span.get('source_id') and span['source_id'] != row['source_id']
                      or identity[2] and identity[2] != row['version_id']):
                    reason = 'frozen_source_identity_mismatch'
                else:
                    current = json.loads(row['scope_rights_json']) or json.loads(row['rights_json'])
                    reason = (None if current.get('index_allowed') else 'rights_not_cleared')
                    if current.get('display_allowed') is False or current.get('local_display_allowed') is False:
                        reason = 'source_display_not_permitted'
                    if current.get('status') == 'license_identified' and not current.get('scope_policy_version'):
                        reason = 'legacy_source_scope_review_required'
                    reason = reason or usage_rejection(current, usage_scope)
            except (OSError, sqlite3.Error, ValueError, TypeError):
                reason = 'current_source_rights_unavailable'
        memo[identity] = reason
        return reason

    def project(item, *, span_reference=False):
        if isinstance(item, dict):
            if span_reference and set(item) == {'$frozen_object'}:
                if resolve_span is None:
                    ref = str(item['$frozen_object'])
                    blocked[ref] = {'object_id': ref, 'reason': 'frozen_span_resolver_required'}
                    return {**item, 'content_status': 'withheld_current_rights',
                            'reason': 'frozen_span_resolver_required'}
                try:
                    return project(resolve_span(item), span_reference=True)
                except (OSError, sqlite3.Error, ValueError, KeyError):
                    ref = str(item['$frozen_object'])
                    blocked[ref] = {'object_id': ref, 'reason': 'frozen_span_unavailable'}
                    return {**item, 'content_status': 'withheld_current_rights', 'reason': 'frozen_span_unavailable'}
            if isinstance(item.get('span_id'), str) and RAW_FIELDS & set(item):
                reason = rights(item)
                if reason:
                    blocked[item['span_id']] = {'span_id': item['span_id'],
                        'source_id': item.get('source_id'), 'reason': reason}
                    return {key: project(child) for key, child in item.items() if key in METADATA} | {
                        'content_status': 'withheld_current_rights', 'reason': reason}
            return {key: ([project(child, span_reference=True) for child in children]
                          if key == 'evidence_spans' and isinstance(children, list) else project(children))
                    for key, children in item.items()}
        if isinstance(item, list):
            return [project(child, span_reference=span_reference) for child in item]
        if isinstance(item, tuple):
            return tuple(project(child, span_reference=span_reference) for child in item)
        return item

    try:
        projected = project(value)
        return {'value': projected, 'raw_content_allowed': not blocked,
                'blocked_spans': list(blocked.values()), 'checked_span_count': len(checked),
                'policy': 'frozen-source-reading-rights-1',
                'frozen_bytes_modified': False}
    finally:
        if conn is not None:
            conn.close()
