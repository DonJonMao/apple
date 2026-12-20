"""Prepare an immutable set of report objects before acquiring SQLite's writer.

These SHA-256 digests detect corrupt or mixed local content. They are not an
authentication mechanism against a party able to rewrite the entire database.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from healthzip.science.contracts import canonical_hash

from .report_versions import PUBLICATION_VERSION, REPORT_VERSION, check_calendar_version

_PREFIX = "r3:"
_METADATA = {
    "created_at", "content_signature", "freeze_request_id", "report_id_signature_algorithm",
    "freeze_request_signature", "request_owner", "request_scope", "input_snapshot", "report_id",
    "receipt_digest",
}


def content_digest(manifest_json, markdown):
    digest = hashlib.sha256(manifest_json.encode())
    digest.update(b"\0")
    digest.update(markdown.encode())
    return digest.hexdigest()


def _namespace(path):
    return canonical_hash([str(path.resolve()), path.stat().st_ino, "local"])


def _address(namespace, kind, data):
    # Preserve the original workspace scope without requiring the original
    # filesystem path or inode when reopening an offline SQLite backup.
    digest = hashlib.sha256((namespace + "\0" + kind + "\0").encode())
    digest.update(data)
    return f"{_PREFIX}{namespace}:{kind}:{digest.hexdigest()}"


def object_kind(identity):
    if not identity.startswith(_PREFIX):
        return None
    parts = identity.split(":")
    if len(parts) != 4:
        raise ValueError("frozen_report_object_format")
    return parts[2]


def check_object(identity, kind, data):
    if identity.startswith(_PREFIX) and _address(identity.split(":")[1], kind, data) != identity:
        if kind == "report-multi-period-part":
            raise ValueError("frozen_multi_period_member_digest_mismatch")
        raise ValueError("frozen_report_object_digest_mismatch")


def check_analysis(run_id, data):
    if hashlib.sha256(data).hexdigest() != run_id:
        raise ValueError("frozen_report_analysis_digest_mismatch")


class PreparedContent:
    """Single-use object sink for the existing question, calendar and part writers."""

    def __init__(self, repo):
        self.path = repo.path
        self.conn = repo.conn
        self.namespace = _namespace(self.path)
        self.objects = {}

    def stage(self, kind, encoded):
        data = encoded if isinstance(encoded, bytes) else encoded.encode()
        if len(data) > self.conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH):
            raise sqlite3.DataError("string or blob too big")
        identity = _address(self.namespace, kind, data)
        self.objects[identity] = kind, data
        return {"$frozen_object": identity}

    def write(self):
        created = datetime.now(timezone.utc).isoformat()
        self.conn.executemany(
            "INSERT OR IGNORE INTO report_content_object VALUES(?,?,?,CAST(? AS TEXT),?)",
            ((identity, "local", kind, data, created) for identity, (kind, data) in self.objects.items()),
        )
        if _namespace(self.path) != self.namespace:
            raise ValueError("frozen_report_workspace_changed_during_batch")


def verification_token(repo, ids, run_id):
    # SQLite data_version advances on other connections' writes. total_changes
    # advances on our own. Never compare these values across connections.
    return repo.conn, repo.one("PRAGMA data_version")[0], repo.conn.total_changes, ids, run_id


def verify_objects(repo, ids, run_id):
    # Read just the content of the specific issue, as bytes. This covers a
    # conflicting INSERT OR IGNORE and a damaged child behind an intact header.
    rows = repo.conn.execute("""SELECT object_id,kind,CAST(payload_json AS BLOB)
        FROM report_content_object WHERE user_id='local'
        AND object_id IN (SELECT value FROM json_each(?))""", (json.dumps(ids),))
    found = 0
    for identity, kind, data in rows:
        check_object(identity, kind, data)
        found += 1
    if found != len(ids):
        raise ValueError("frozen_report_content_missing")
    row = repo.one("SELECT CAST(result_json AS BLOB) FROM analysis_run WHERE run_id=?", (run_id,))
    if not row:
        raise ValueError("frozen_report_analysis_missing")
    check_analysis(run_id, row[0])


def validation_receipt(snapshot, cache_binding, run_id, ids, with_judgment):
    return {"version": PUBLICATION_VERSION, "snapshot": snapshot, "cache_binding": cache_binding, "analysis_id": run_id,
            "objects_digest": canonical_hash(ids), "with_judgment": with_judgment}


def check_cache(repo, cached, snapshot, cache_binding, version):
    if not isinstance(cached, tuple) or len(cached) != 5:
        raise ValueError("frozen_report_cache_invalid")
    raw, text, digest, judgment, ids = cached
    if (not isinstance(raw, str) or not isinstance(text, str) or content_digest(raw, text) != digest
            or not isinstance(ids, tuple) or not isinstance(judgment, bool)):
        raise ValueError("frozen_report_cache_digest_mismatch")
    manifest = json.loads(raw)
    receipt = manifest.get("validation") or {}
    run_id = receipt.get("analysis_id")
    if (not run_id or version != manifest.get("version")
            or receipt != validation_receipt(snapshot, cache_binding, run_id, ids, judgment)
            or manifest.get("content_ref") not in ids or manifest.get("reading_ref") not in ids):
        raise ValueError("frozen_report_cache_validation_mismatch")
    if getattr(repo, "_verified_calendar_content", None) != verification_token(repo, ids, run_id):
        verify_objects(repo, ids, run_id)


def verified_history(repo, identity, user_id="local"):
    """Authenticate the selected issue before trusting a projected SQL candidate."""
    from .report_objects import _read_object_json

    manifest, _ = read_manifest(repo, identity, user_id)
    header = manifest
    reference = manifest.get("reading_ref") or manifest.get("content_ref")
    if reference:
        header = json.loads(_read_object_json(repo, {"$frozen_object": reference}, user_id))
    if not isinstance(header, dict):
        raise ValueError("frozen_report_header_invalid")
    return header


def read_manifest(repo, report_id, user_id="local"):
    row = repo.one("""SELECT payload_json,markdown,created_at FROM joint_period_report
        WHERE report_id=? AND user_id=?""", (report_id, user_id))
    if row is None:
        raise ValueError("joint_report_not_found")
    raw, markdown, created_at = row
    try:
        saved = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError("frozen_report_manifest_invalid") from exc
    if not isinstance(saved, dict):
        raise ValueError("frozen_report_manifest_invalid")
    version = saved.get("version")
    check_calendar_version(version)
    current = version in {REPORT_VERSION, "joint-period-report-4.30.0", "joint-period-report-4.30.1"} or str(saved.get("reading_ref", "")).startswith(_PREFIX)
    if current or (version == "joint-period-report-4.29.2" and "content_signature" in saved):
        manifest = {key: value for key, value in saved.items() if key not in _METADATA}
        expected = content_digest(json.dumps(manifest, ensure_ascii=False), markdown)
        if (saved.get("report_id") != report_id or created_at != saved.get("created_at")
                or saved.get("content_signature") != expected):
            raise ValueError("frozen_report_signature_mismatch")
        if current:
            check_receipt(saved, report_id, created_at)
    return saved, markdown


def check_receipt(saved, report_id, created_at):
    """Verify the lightweight manifest without opening its Markdown or trajectories."""
    validation = saved.get("validation") or {}
    if (saved.get("report_id") != report_id or created_at != saved.get("created_at")
            or not isinstance(validation, dict) or validation.get("version") != PUBLICATION_VERSION
            or validation.get("snapshot") != saved.get("input_snapshot")
            or saved.get("receipt_digest") != canonical_hash(
                {key: value for key, value in saved.items() if key != "receipt_digest"})):
        raise ValueError("frozen_report_receipt_mismatch")
