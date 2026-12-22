"""Authoritative import receipts shared by all transports of a training entity.

These writes run inside the same transaction as the accepted graph, proposed
change or explicit decision. A receipt never advances merely by seeing a file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from uuid import NAMESPACE_URL, uuid5

from .exchange_history import digest, lineage
from .semantics import TrainingError, json_text, timestamp


def _id(*parts):
    return str(uuid5(NAMESPACE_URL, "healthzip-exchange:" + json_text(parts)))


def record_legacy(svc, name, row, *, csv_line=False):
    # The repository checks the physical row and parent before this call.
    # Retain the first transport label when the same file is renamed.
    key = ("legacy:csv:" if csv_line else "legacy:") + row["fingerprint"]
    if not csv_line and _import_record(svc, key):
        return
    saved = svc.conn.execute(
        "INSERT INTO training_import_record(source_name,source_uuid,source_revision,"
        "payload_hash,local_uuid,local_revision,raw_json,imported_at) VALUES(?,?,NULL,?,?,0,?,?)",
        (name, key, digest(row), "legacy:" + row["matched"] if csv_line else key,
         json_text(row), timestamp()),
    )
    if saved.rowcount != 1:
        raise TrainingError("旧组导入回执未保存，请核对原件")


def _import_record(svc, key):
    # A transport label is not a source identity. A renamed file or another
    # caller must encounter the same edit, decision and tombstone as before.
    records = svc.conn.execute(
        "SELECT * FROM training_import_record WHERE source_uuid=? ORDER BY source_name", (key,)
    ).fetchall()
    if len(records) <= 1 or key.startswith("legacy:"):
        return records[0] if records else None
    # Older workspaces can have competing heads from different filenames.
    # Keep every old receipt intact. The first explicit resolution establishes
    # a single, new entity cursor. No label or timestamp elects a winner.
    unified = [r for r in records if json.loads(r["raw_json"]).get("sync", {}).get("unified")]
    if len(unified) == 1:
        return unified[0]
    if unified:
        raise TrainingError("训练实体有多份已裁决收据，本场未导入，请核对备份")
    label = _id("review", key, [r["source_name"] for r in records])
    return {"source_name": label, "source_revision": None, "local_revision": 0,
            "payload_hash": "", "raw_json": "{}"}


def _matches_local(svc, row, base):
    """An auto-derived rest revision carries no exchange fields.

    Require a contiguous chain. An intervening user edit (even if reverted),
    missing event or another kind of child still requires independent review.
    """
    revision = row["revision"]
    if base == revision:
        return True
    if not row.get("set_uuid") or not base or base > revision:
        return False
    changes = svc.conn.execute(
        "SELECT base_revision FROM training_event WHERE user_id=? AND entity_type='set' "
        "AND entity_id=? AND status='applied' AND action='derive_rest' "
        "AND base_revision>=? AND base_revision<? "
        "AND json_extract(after_json,'$.revision')=base_revision+1 ORDER BY base_revision",
        (svc.user_id, row["set_uuid"], base, revision),
    )
    for entry in changes:
        if entry[0] != base:
            return False
        base += 1
    return base == revision


@dataclass
class _Sources:
    """Only locally proven heads can stand in for a missing import receipt."""

    histories: dict
    native: dict = field(default_factory=dict)
    origin: dict = field(default_factory=dict)

    def edges(self, key, row):
        return self.histories.get(key, row.get("source_bases"))

    def observe(self, key, row, payload, local):
        """Construct a temporary baseline without modifying any receipts."""
        value = digest(payload)
        revision = row["revision"]
        ancestors, tip, verified = lineage(key, revision, value, local.get(key))
        if verified:
            sync = {"applied_revision": revision, "applied_hash": value,
                    "applied_tip": tip, "tip": tip, "covered": list(ancestors.values())}
            raw = {"sync": sync}
            if key.startswith("session:"):
                raw["record"] = {**payload, "feedback": row.get("feedback")}
            self.native[key] = {"local_revision": revision, "source_revision": revision,
                                "payload_hash": value, "raw_json": json_text(raw)}


class _Revision:
    """Track observed versions separately from the head authorized to replace local data.

    Backups share identifiers and revision numbers. Only exact fingerprints
    establish replay. Observed ancestors are useful for replay suppression,
    never as the base for a subsequent write.
    """

    def __init__(self, svc, name, key, row, payload, bases):
        self.svc, self.name, self.key = svc, name, key
        self.revision = row.get("revision")
        if self.revision is not None and (type(self.revision) is not int or self.revision < 1):
            raise TrainingError("来源修订须为正整数或留空")
        self.digest = digest(payload)
        self.ancestors, self.tip, self.verified = lineage(
            key, self.revision, self.digest, bases.edges(key, row)
        )
        self.previous = _import_record(svc, key)
        if self.previous:
            self.name = self.previous["source_name"]
        else:
            self.previous = bases.native.get(key)
        self.event_id = _id("exchange", key, self.tip)
        self.base = self.previous["local_revision"] if self.previous else 0
        self.seen = self.previous["source_revision"] if self.previous else None
        prior = json.loads(self.previous["raw_json"]) if self.previous else {}
        self.sync = prior.get("sync", {"applied_revision": self.seen})
        # A pending record only describes a proposal. Older receipts may not
        # have saved the last accepted fields, so do not infer them from it.
        self.applied_record = (prior.get("applied_record")
                               if self.sync.get("decision") in {"pending", "keep_current"}
                               else prior.get("record"))
        self.applied = self.sync["applied_revision"]
        self.covered = set(self.sync.get("covered", ()))
        if (self.previous and self.revision == self.seen
                and self.previous["payload_hash"] == self.digest and self.sync.get("event_id")):
            # Older queues keyed their event by the transport label. Reuse
            # exactly that stored ID when reopening the original proposal.
            self.event_id = self.sync["event_id"]
        # Pre-upgrade hashes did not bind event identity. They still suppress
        # duplicate snapshots, but cannot authorize a different replacement.
        self.raw = {"record": row, "transport": name,
                    "origin": {k: bases.origin.get(k) for k in ("workspace_uuid", "activation_id", "legacy_checked")},
                    "upstream": bases.origin.get("receipts", {}).get(key)}
        self.state = self._state()

    def _state(self):
        if not self.previous:
            return "new"
        conflict = self.svc.conn.execute(
            "SELECT resolved_by_event_id FROM training_conflict WHERE user_id=? AND event_id=?",
            (self.svc.user_id, self.event_id),
        ).fetchone()
        if conflict:
            return "retry" if conflict[0] else "pending"
        same = self.previous["payload_hash"] == self.digest
        # A relay can have fewer local revisions than its source. Equal
        # content is a no-op, never authority to rebind the accepted head.
        earlier = self.verified and self.seen is not None and self.revision < self.seen
        if ((same and (self.revision == self.seen or earlier))
                or (self.revision == self.applied and self.sync.get("applied_hash") == self.digest)):
            return "retry"
        if self.tip in self.covered:
            return "older"
        if self.revision is None or (self.seen is not None and self.revision <= self.seen):
            # A smaller number without evidence of ancestry can be a new
            # edit on a different copy. Preserve it for an explicit decision.
            return "collision"
        return "advanced" if same else "changed"

    def follows_applied(self):
        """Common ancestry permits a comparison, not necessarily an automatic write."""
        tip = self.sync.get("applied_tip")
        return bool(self.verified and tip and self.ancestors.get(self.applied) == tip)

    def permits_replacement(self):
        if not self.previous:
            return True
        if (not self.follows_applied() or self.state == "collision"
                or self.sync.get("decision") in {"pending", "keep_current"}):
            return False
        # The latest receipt is not the complete set of unresolved proposals.
        if self.key.startswith("exercise:"):
            kind, uid = "session_exercise", self.key[9:]
        elif self.key.startswith("session:"):
            kind, uid = "session", self.key[8:]
        else:
            kind, uid = "set", self.key
        return not self.svc.conn.execute(
            "SELECT 1 FROM training_conflict WHERE user_id=? AND entity_type=? "
            "AND entity_id=? AND resolved_by_event_id IS NULL",
            (self.svc.user_id, kind, uid),
        ).fetchone()

    def save(self, current):
        if self.sync.get("tip"):
            self.covered.add(self.sync["tip"])
        self.covered.update(self.ancestors.values())
        pending = current.get("status") == "conflicted"
        if pending and self.key.startswith("session:") and self.applied_record:
            # Keep this private to the destination. Only sync metadata is relayed.
            self.raw["applied_record"] = self.applied_record
        progress = {
            "unified": True,
            "event_id": self.event_id,
            "covered": sorted(self.covered),
            "tip": self.tip,
            "applied_tip": self.sync.get("applied_tip") if pending else self.tip,
            "applied_revision": self.applied if pending else self.revision,
            "applied_hash": (self.sync.get("applied_hash", self.previous["payload_hash"])
                             if pending and self.previous else None if pending else self.digest),
            "decision": "pending" if pending else "applied",
        }
        self.svc._require_one(self.svc.conn.execute(
            "INSERT INTO training_import_record(source_name,source_uuid,source_revision,"
            "payload_hash,local_uuid,local_revision,raw_json,imported_at) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(source_name,source_uuid) DO UPDATE SET source_revision=excluded.source_revision,"
            "payload_hash=excluded.payload_hash,local_revision=excluded.local_revision,"
            "raw_json=excluded.raw_json,imported_at=excluded.imported_at",
            (self.name, self.key, self.revision, self.digest, self.key,
             self.base if pending else current["revision"],
             json_text({**self.raw, "sync": progress}), timestamp()),
        ))


def _decision_receipt(svc, conflict, choice):
    """The same source version must be selectable in the preview and in the write lock."""
    key = ("session:" if conflict["entity_type"] == "session" else "") + conflict["entity_id"]
    row = _import_record(svc, key)
    head = json.loads(row["raw_json"]).get("sync", {}).get("event_id") if row else None
    if head == conflict["event_id"]:
        return row
    if choice != "keep_current":
        if not head:
            raise TrainingError("缺少对应的导入回执，请保留当前记录并核对原件")
        raise TrainingError("已收到其他来源版本，请核对最新文件。旧提案没有覆盖实绩。")


def _record_decision(svc, conflict, choice, current):
    """Called inside the decision transaction, before a subsequent file can arrive."""
    if (conflict.get("proposed") or {}).get("source_structure"):
        return  # The whole-graph proposal has its own scope, not a parent-only cursor.
    row = _decision_receipt(svc, conflict, choice)
    if not row:
        return
    raw = json.loads(row["raw_json"])
    raw["sync"]["decision"] = choice
    baseline = row["local_revision"]
    if choice == "apply_proposed":
        raw.pop("applied_record", None)
        baseline = current["revision"]
        raw["sync"]["applied_revision"] = row["source_revision"]
        raw["sync"]["applied_hash"] = row["payload_hash"]
        raw["sync"]["applied_tip"] = raw["sync"].get("tip")
    svc._require_one(svc.conn.execute(
        "UPDATE training_import_record SET raw_json=?,local_revision=? WHERE source_name=? AND source_uuid=?",
        (json_text(raw), baseline, row["source_name"], row["source_uuid"]),
    ))
