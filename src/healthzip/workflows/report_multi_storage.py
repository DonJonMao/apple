"""Bounded immutable storage for the members of a frozen multi-period report."""
from __future__ import annotations

import hashlib
import json
import math

FORMAT = "report-multi-period-members-1"
PART_KIND = "report-multi-period-part"
PART_BYTES = 8 * 1024 * 1024
MONOLITHIC_BYTES = 32 * 1024 * 1024
BATCH_ITEMS = 1024
_SHAPE_DEPTH = 4
_SHAPE_WIDTH = BATCH_ITEMS // 4
_SHAPE_WORK = 512


class JsonInspection:
    """Request-local numeric/key checks; encoded caches contain only members.

    The graph belongs to this save and stays read-only. There is no per-child
    feature table. Strong roots protect identities during the initial scan;
    the temporary seen set is released before any large encoding is retained.
    """

    def __init__(self, value, *, members=None):
        self._root = value
        self._members = members
        self._seen = set()
        self.fast_compatible = True
        self.string_keys = True
        self.ordinary_json = True
        self._encoded_members = None
        self.compact_bytes = None
        if members is not None:
            self._scan_members(members)
        self._scan_fast(value)
        self._seen.clear()

    def _scan_fast(self, value):
        if not self.fast_compatible:
            return
        pending = [(value,)]
        while pending:
            for item in pending.pop():
                kind = type(item)
                if kind is str or item is None or kind is bool:
                    continue
                if kind is int:
                    if not -(2**63) <= item <= 2**64 - 1:
                        self.fast_compatible = False
                        return
                elif kind is float:
                    if not math.isfinite(item):
                        self.fast_compatible = False
                        return
                elif isinstance(item, (dict, list, tuple)):
                    if id(item) in self._seen:
                        continue
                    self._seen.add(id(item))
                    pending.append(item.values() if isinstance(item, dict) else item)
                elif isinstance(item, int) and not -(2**63) <= item <= 2**64 - 1:
                    self.fast_compatible = False
                    return
                elif isinstance(item, float) and not math.isfinite(item):
                    self.fast_compatible = False
                    return

    def _scan_members(self, value):
        pending = [(value,)]
        while pending:
            for item in pending.pop():
                kind = type(item)
                if kind is str or item is None or kind is bool:
                    continue
                if kind is int:
                    if not -(2**63) <= item <= 2**64 - 1:
                        self.fast_compatible = False
                elif kind is float:
                    if not math.isfinite(item):
                        self.fast_compatible = False
                elif isinstance(item, (dict, list, tuple)):
                    if id(item) in self._seen:
                        continue
                    self._seen.add(id(item))
                    if kind is dict:
                        if self.ordinary_json and any(type(key) is not str for key in item):
                            self.ordinary_json = False
                        if not self.ordinary_json and self.string_keys and any(not isinstance(key, str) for key in item):
                            self.string_keys = False
                    elif kind not in (list, tuple):
                        # Custom containers retain the old normalization and
                        # encoder behavior, without extra method assumptions.
                        self.ordinary_json = False
                    pending.append(item.values() if isinstance(item, dict) else item)
                else:
                    self.ordinary_json = False
                    if isinstance(item, int) and not -(2**63) <= item <= 2**64 - 1:
                        self.fast_compatible = False
                    elif isinstance(item, float) and not math.isfinite(item):
                        self.fast_compatible = False

    def can_cache_members(self, multi):
        return self._members is multi and type(multi) is dict and self.string_keys and self.ordinary_json

    def encoded_members(self, multi):
        if not self.can_cache_members(multi):
            return None
        if self._encoded_members is None:
            self._encoded_members = {key: _canonical(value) for key, value in multi.items()}
            # These are actual encoded bytes, so every repeated JSON edge is
            # counted. Compact JSON cannot be longer than legacy separators.
            self.compact_bytes = 2 + max(0, len(multi) - 1) + sum(
                len(_canonical(key)) + 1 + len(encoded) for key, encoded in self._encoded_members.items())
        return self._encoded_members

    def release_encodings(self):
        self._encoded_members = None
        self.compact_bytes = None


def fast_json_compatible(value):
    return JsonInspection(value).fast_compatible


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _digest(encoded):
    return hashlib.sha256(encoded).hexdigest()


def _wide(value, depth=_SHAPE_DEPTH, width=_SHAPE_WIDTH):
    # Large member graphs can hide their record arrays below nested profile
    # headers. Partition before trial-encoding those same parents repeatedly.
    kind = type(value)
    if kind is dict:
        children = value.values()
    elif kind is list or kind is tuple:
        children = value
    else:
        return kind is str and len(value) > PART_BYTES // 4
    if len(children) > width:
        return True
    if depth > 0:
        for child in children:
            if _wide(child, depth - 1, width):
                return True
    return False


def _prepare_members_first(value):
    """Bounded routing only; actual encoded bytes still establish every fit."""
    pending = [(iter((value,)), _SHAPE_DEPTH)]
    for _ in range(_SHAPE_WORK):
        while pending:
            children, depth = pending[-1]
            try:
                item = next(children)
                break
            except StopIteration:
                pending.pop()
        else:
            return False
        kind = type(item)
        if kind in (dict, list, tuple):
            if len(item) > _SHAPE_WIDTH:
                return True
            if depth:
                children = item.values() if kind is dict else item
                pending.append((iter(children), depth - 1))
        elif kind is str and len(item) > PART_BYTES // 4:
            return True
    # An inconclusive lookahead may prepare real bytes, never skip encoding.
    return bool(pending)


def _normalized_member(value):
    # Only actual non-string keys require JSON coercion. Searching encoded
    # bytes also matched ordinary string source IDs, repeatedly decoding large
    # members and every subsequent partition of the same member.
    pending, seen = [(value,)], set()
    while pending:
        for item in pending.pop():
            if isinstance(item, dict):
                if any(not isinstance(key, str) for key in item):
                    return json.loads(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
                children = item.values()
            elif isinstance(item, (list, tuple)):
                children = item
            else:
                continue
            if id(item) not in seen:
                seen.add(id(item))
                pending.append(children)
    return value


def _key(value):
    # JSON coerces an integer source identity to its text key. Use the same
    # conversion for unusual JSON-compatible keys when partitioning a mapping.
    return value if isinstance(value, str) else next(iter(json.loads(json.dumps({value: None}))))


def _index(kind, children, budget, store):
    node = {kind: children}
    encoded = _canonical(node)
    if len(encoded) <= budget:
        return {"index": store(encoded), "sha256": _digest(encoded)}
    if len(children) < 2 or kind == "item":
        raise ValueError("frozen_multi_period_index_exceeds_storage_limit")
    middle = len(children) // 2
    if kind == "fields":
        items = list(children.items())
        left, right = dict(items[:middle]), dict(items[middle:])
        outer = "map"
    else:
        left, right = children[:middle], children[middle:]
        outer = kind
    parent = {outer: [_index(kind, left, budget, store), _index(kind, right, budget, store)]}
    encoded = _canonical(parent)
    # Another level cannot make two fixed-size reference descriptors smaller.
    # Reject an impossible row budget instead of indefinitely wrapping indexes.
    if len(encoded) > budget:
        raise ValueError("frozen_multi_period_index_exceeds_storage_limit")
    return {"index": store(encoded), "sha256": _digest(encoded)}


def _save(value, budget, store, *, encoded=None):
    if encoded is None:
        encoded = _canonical(value)
    if len(encoded) <= budget:
        return {"reference": store(encoded), "sha256": _digest(encoded)}
    if isinstance(value, dict):
        if len(value) <= BATCH_ITEMS:
            fields = {_key(key): _save(item, budget, store) for key, item in value.items()}
            return _index("fields", fields, budget, store)
        items = list(value.items())
        stride = min(BATCH_ITEMS, max(1, (len(items) + 1) // 2))
        chunks = [_save(dict(items[start:start + stride]), budget, store)
                  for start in range(0, len(items), stride)]
        return _index("map", chunks, budget, store)
    if isinstance(value, (list, tuple)):
        if len(value) == 1:
            return _index("item", _save(value[0], budget, store), budget, store)
        stride = min(BATCH_ITEMS, max(1, (len(value) + 1) // 2))
        chunks = [_save(value[start:start + stride], budget, store)
                  for start in range(0, len(value), stride)]
        return _index("list", chunks, budget, store)
    if isinstance(value, str) and len(value) > 1:
        middle = len(value) // 2
        return _index("text", [_save(value[:middle], budget, store),
                               _save(value[middle:], budget, store)], budget, store)
    raise ValueError("frozen_multi_period_member_exceeds_storage_limit")


def _commit_buffer(plan, store):
    if isinstance(plan, bytes):
        return {"reference": store(plan), "sha256": _digest(plan)}
    return plan


def _mapping_buffer(pending):
    parts = [b"{"]
    for _, key, value in pending:
        if len(parts) > 1:
            parts.append(b",")
        parts.extend((key, b":", value))
    parts.append(b"}")
    return b"".join(parts)


def _plan_mapping(value, budget, store):
    pending, fields, size, oversized = [], {}, 2, False
    for key in sorted(value):
        encoded_key = _canonical(key)
        child = _buffer_plan(value[key], budget, store)
        if isinstance(child, bytes):
            size += len(encoded_key) + 1 + len(child) + bool(pending or fields)
        else:
            oversized = True
        if oversized or size > budget:
            # Only an actual byte overflow (or an oversized child) permits
            # writing temporary children. A fitting mapping has no orphan rows.
            oversized = True
            for name, _, item in pending:
                fields[name] = _commit_buffer(item, store)
            pending.clear()
            fields[key] = _commit_buffer(child, store)
        else:
            pending.append((key, encoded_key, child))
    if oversized or size > budget:
        return _index("fields", fields, budget, store)
    return _mapping_buffer(pending)


def _plan_sequence(value, budget, store):
    pending, chunks, size, oversized = [], [], 2, False

    def flush():
        nonlocal size
        if pending:
            chunks.append(_commit_buffer(b"[" + b",".join(pending) + b"]", store))
            pending.clear()
        size = 2

    for item in value:
        # Encode each original item once, not successive overlapping halves.
        # An item that fits stays whole, even if a nested array is very wide.
        encoded = _canonical(item)
        if len(encoded) + 2 > budget:
            oversized = True
            flush()
            child = _buffer_plan(item, budget, store, encoded=encoded)
            chunks.append(_index("item", _commit_buffer(child, store), budget, store))
        else:
            extra = len(encoded) + bool(pending)
            if size + extra > budget:
                oversized = True
                flush()
                extra = len(encoded)
            pending.append(encoded)
            size += extra
    if not oversized and size <= budget:
        return b"[" + b",".join(pending) + b"]"
    flush()
    return _index("list", chunks, budget, store)


def _buffer_plan(value, budget, store, *, encoded=None):
    """Return a fitting buffer or an existing FORMAT1 oversized-value node.

    Only ordinary string-key JSON reaches this path, after complete member
    encoding has also checked cycles. Shape selects a shallow buffer frontier;
    it cannot prove overflow or force a fitting parent into persistent parts.
    No per-container metadata survives this recursion. Pending byte prefixes
    are flushed once actual lengths prove overflow, not accumulated for the
    entire member. Unknown narrow children retain the stdlib trial/fallback.
    """
    if encoded is None and (type(value) not in (dict, list, tuple) or not _prepare_members_first(value)):
        encoded = _canonical(value)
    if encoded is not None and len(encoded) <= budget:
        return encoded
    if type(value) is dict:
        return _plan_mapping(value, budget, store)
    if type(value) in (list, tuple):
        return _plan_sequence(value, budget, store)
    if type(value) is str and len(value) > 1:
        middle = len(value) // 2
        children = [_commit_buffer(_buffer_plan(part, budget, store), store)
                    for part in (value[:middle], value[middle:])]
        return _index("text", children, budget, store)
    raise ValueError("frozen_multi_period_member_exceeds_storage_limit")


def make_manifest(multi, *, budget, store, _inspection=None):
    inspection = _inspection or JsonInspection(multi, members=multi)
    cached = inspection.encoded_members(multi)
    fields = {}
    for key, value in multi.items():
        # Ordinary string-key JSON members are already canonical byte buffers.
        # Other graphs retain whole-member JSON key conversion/collision rules.
        if cached is not None:
            fields[key] = _commit_buffer(_buffer_plan(value, budget, store, encoded=cached[key]), store)
        else:
            fields[key] = _save(_normalized_member(value), budget, store)
    return {"version": FORMAT, "fields": fields, "sha256": _digest(_canonical(fields))}


def monolithic_encoding(multi, *, budget, _inspection=None):
    """Keep small normal reports on the exact legacy single-encoding path."""
    if _inspection is not None and _inspection.can_cache_members(multi):
        # Small reports at the normal 32 MiB limit try their old encoder first.
        # A bounded shape lookahead or constrained row budget may prepare
        # member encodings early, but only actual bytes prove a skip.
        if budget < MONOLITHIC_BYTES or _prepare_members_first(multi):
            _inspection.encoded_members(multi)
            if _inspection.compact_bytes > budget:
                return None
    if not _wide(multi, depth=1, width=16_384):
        encoded = json.dumps(multi, ensure_ascii=False, sort_keys=True)
        if len(encoded.encode()) <= budget:
            return encoded
    return None


def is_manifest(value):
    return isinstance(value, dict) and value.get("version") == FORMAT


def restore_members(manifest, *, fetch, decode, fields=None):
    """Validate the manifest and read just the requested top-level members."""
    saved = manifest["fields"]
    if _digest(_canonical(saved)) != manifest["sha256"]:
        raise ValueError("frozen_multi_period_manifest_digest_mismatch")

    def restore(node):
        reference = node.get("reference") or node.get("index")
        if reference:
            encoded = fetch(reference)
            if _digest(encoded) != node["sha256"]:
                raise ValueError("frozen_multi_period_member_digest_mismatch")
            value = decode(encoded)
            return restore(value) if "index" in node else value
        if "fields" in node:
            return {key: restore(child) for key, child in node["fields"].items()}
        if "map" in node:
            return {key: value for child in node["map"] for key, value in restore(child).items()}
        if "item" in node:
            return [restore(node["item"])]
        if "list" in node:
            return [value for child in node["list"] for value in restore(child)]
        if "text" in node:
            return "".join(restore(child) for child in node["text"])
        raise ValueError("invalid_frozen_multi_period_member")

    selected = saved if fields is None else (key for key in fields if key in saved)
    return {key: restore(saved[key]) for key in selected}


def restore_audit_members(manifest, objects):
    return restore_members(manifest, fetch=lambda ref: _canonical(objects[ref["$frozen_object"]]), decode=json.loads)


def collect_audit_parts(manifest, fetch):
    """Follow the manifest's structural links, never original-data fields."""
    def visit(node):
        if "reference" in node:
            fetch(node["reference"])
        elif "index" in node:
            visit(fetch(node["index"]))
        elif "fields" in node:
            for child in node["fields"].values():
                visit(child)
        elif "item" in node:
            visit(node["item"])
        else:
            kind = next((name for name in ("map", "list", "text") if name in node), None)
            if kind is None:
                raise ValueError("invalid_frozen_multi_period_member")
            for child in node[kind]:
                visit(child)

    for descriptor in manifest["fields"].values():
        visit(descriptor)
