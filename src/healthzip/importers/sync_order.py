"""Decide one source event under the same writer lock as its mutation."""

from __future__ import annotations

from dataclasses import dataclass

from healthzip.db import sync_receipts as receipts
from healthzip.normalize import stable_fingerprint


@dataclass(frozen=True)
class Change:
    kind: str
    data: dict | None
    error: str | None
    table: str
    upstream: str | None
    version: int | None
    key: str
    content: str
    event_id: str | None
    previous: str | None


@dataclass(frozen=True)
class Delivery:
    location: str | None
    ordered: bool
    confirmation: str | None = None
    stream: str | None = None
    filename: str | None = None
    seen_paths: frozenset[str] = frozenset()

    def follows(self, head):
        if not self.ordered or not head.stream:
            return False
        if self.filename and self.filename == head.origin:
            return True
        if self.stream != head.stream:
            return False
        # The API has one ordered stream per (kind, source). A folder may
        # advance across files only in the declared order within this scan.
        return self.filename is None or head.origin in self.seen_paths


@dataclass(frozen=True)
class Decision:
    reason: str | None = None
    current: str | None = None
    accept: str | None = None
    confirmation: str | None = None


def validate_event(record):
    if "sync_version" in record and record["sync_version"] is None:
        return "invalid_sync_version"
    if not ({"sync_event_id", "sync_previous_event_id"} & record.keys()):
        return None
    identity, previous = record.get("sync_event_id"), record.get("sync_previous_event_id")

    def valid(value):
        return isinstance(value, str) and 0 < len(value) <= 256 and value.strip() == value

    if ("sync_version" in record or "sync_previous_event_id" not in record
            or not valid(identity) or identity.startswith(receipts.LEGACY_PREFIX)
            or previous == identity or (previous is not None and not valid(previous))):
        return "invalid_sync_event"
    return None


def _version_decision(repo, change, delivery):
    version = change.version
    if version is not None and (type(version) is not int or not 0 <= version < 2**63):
        return Decision("invalid_sync_version")
    # A same-version review can itself change the selected head. Select its
    # last mutation, ignoring later delivery attempts. A first tombstone has
    # no physical effect and is represented by the first duplicate receipt.
    last = repo.one("""SELECT sync_version,record_digest,id FROM ingest_event
        WHERE entity_key=? AND status='processed' AND sync_version IS NOT NULL
        AND event_kind NOT IN ('stale','kept')
        ORDER BY sync_version DESC, CASE WHEN event_kind='duplicate' THEN id ELSE -id END
        LIMIT 1""", (change.key,))
    if last is None:
        return None
    if version is None:
        return Decision("missing_sync_version")
    if version < last[0]:
        return Decision("stale")
    if version == last[0]:
        if last[1] == change.content:
            return Decision("duplicate")
        current = f"version/{version}/{last[2]}"
        return _review(repo, change, current, delivery, "same_version_conflict")
    return Decision()


def _review(repo, change, current, delivery, reason="unknown_sync_order"):
    token = stable_fingerprint(["sync-review-v2", repo.workspace_uuid, repo.activation_id,
                                change.key, current, change.content, change.version])
    if delivery.confirmation == "keep:" + token or repo.one(
        """SELECT 1 FROM ingest_event WHERE entity_key=? AND event_kind='kept'
           AND json_extract(review_json,'$.confirmation')=? LIMIT 1""", (change.key, token)
    ):
        return Decision("kept", current, confirmation=token)
    if delivery.confirmation == token:
        return Decision(current=current, confirmation=token)
    return Decision(reason, current, confirmation=token)


def decide(repo, source_id, source_kind, change, delivery):
    versioned = _version_decision(repo, change, delivery)
    if versioned is not None:
        return versioned
    key, digest = change.key, change.content
    head = receipts.current(repo, source_id, key)
    if head is None and (delivery.location or change.event_id or change.version is not None):
        head = receipts.legacy_anchor(repo, source_id, source_kind, change.table, key, change.data)
    current = head.event_id if head else None

    if change.event_id:
        existing = receipts.accepted(repo, source_id, change.event_id)
        if existing:
            matches = tuple(existing) == (key, digest, change.previous)
            return Decision("duplicate" if matches else "sync_event_conflict", current)
        if change.previous != current:
            missing = (change.previous and not change.previous.startswith(receipts.LEGACY_PREFIX)
                       and not receipts.accepted(repo, source_id, change.previous))
            return Decision("missing_sync_predecessor" if missing else "sync_predecessor_conflict", current)
        return Decision(current=current, accept=change.event_id)

    if head and head.explicit:
        return Decision("missing_sync_event", current)
    if change.version is not None:
        # A first number is not evidence of continuity with unversioned history.
        return _review(repo, change, current, delivery) if head else Decision()

    confirmation = None
    if head:
        if digest == head.digest:
            return Decision("duplicate", current)
        # A crash may leave already committed lines before the saved cursor.
        # An explicitly ordered append may revisit a value at a *new* offset.
        is_retry = (delivery.filename and delivery.location != delivery.filename
                    and receipts.seen(repo, source_id, key, digest, delivery.location))
        if not delivery.follows(head) or is_retry:
            replay = receipts.seen(repo, source_id, key, digest)
            review = _review(repo, change, current, delivery, "duplicate" if replay else "unknown_sync_order")
            if review.reason:
                return review
            confirmation = review.confirmation
    identity = receipts.LEGACY_PREFIX + stable_fingerprint([key, current, digest])
    return Decision(current=current, accept=identity, confirmation=confirmation)


GUIDANCE = {
    "duplicate": "此内容曾经接收，重放未改变现值。如确需再次采用或恢复，请核对后使用核对码。",
    "unknown_sync_order": "请核对本机和传入内容。确需采用传入变更时，将核对码填入设置后重扫，或用 --confirm-change 指定该码。",
    "missing_sync_predecessor": "先导入所缺的前一事件，再重试本条。请保留原事件标识。",
    "sync_predecessor_conflict": "来源历史已分叉。请核对两边记录后用新事件提交，前一事件填写本机当前事件。",
    "sync_event_conflict": "同一事件标识对应不同内容。请核对来源与历史，另一个变更须用独立事件标识。",
    "missing_sync_event": "此记录已使用事件历史。请补充 sync_event_id 和 sync_previous_event_id 后重试。",
    "missing_sync_entity_id": "请补充来源记录的固定 id 或 uuid。事件标识不能代替记录标识。",
    "missing_sync_version": "此记录已按 sync_version 排序。请保留原来源的递增版本号。",
    "same_version_conflict": "同一版本出现不同内容。请核对原来源并由来源导出更正版本。",
    "invalid_sync_event": "请提供非空字符串 sync_event_id 及 sync_previous_event_id。首条前态填 null，不能混用 sync_version。",
}
