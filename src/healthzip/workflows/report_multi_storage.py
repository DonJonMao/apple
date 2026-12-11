"""Bounded immutable storage for the members of a frozen multi-period report."""
from __future__ import annotations

import hashlib
import json
import math
from typing import NamedTuple

FORMAT = "report-multi-period-members-1"
PART_KIND = "report-multi-period-part"
PART_BYTES = 8 * 1024 * 1024
MONOLITHIC_BYTES = 32 * 1024 * 1024
BATCH_ITEMS = 1024
_SHAPE_DEPTH = 4
_SHAPE_WIDTH = BATCH_ITEMS // 4


class _Features(NamedTuple):
    value: object
    string_keys: bool
    wide_distance: int
    minimum_bytes: int
    reusable: bool


class JsonInspection:
    """Inspect one owned, read-only content graph for this save operation only.

    Container references keep memoized identities alive, including temporary
    partitions. No metadata escapes into a report or survives its save call.
    """

    def __init__(self, value, *, members=None):
        self._root = value
        self._members = members
        self.fast_compatible = True
        self._features = {}
        self._seen = set()
        self._cyclic = False
        self._part_bytes = PART_BYTES
        if members is not None:
            self.features(members)
        self._scan_fast(value)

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

    def features(self, value):
        found = self._features.get(id(value))
        if found is not None:
            return found
        if type(value) not in (dict, list, tuple):
            return None
        # Post-order evaluation visits scalar values once and summarizes shared
        # child containers from their metadata, without walking them again.
        active, pending = set(), [(value, None)]
        while pending:
            item, frame = pending.pop()
            identity = id(item)
            if frame is not None:
                children, keys, distance, minimum, reusable = frame
                for child in children:
                    info = self._features.get(id(child))
                    if info is None:
                        self._cyclic = True
                        reusable = False
                        continue
                    keys &= info.string_keys
                    distance = min(distance, info.wide_distance + 1)
                    minimum += info.minimum_bytes
                    reusable &= info.reusable
                active.remove(identity)
                self._features[identity] = _Features(item, keys, distance, minimum, reusable)
                continue
            if identity in self._features:
                continue
            if identity in active:
                self._cyclic = True
                continue
            active.add(identity)
            self._seen.add(identity)
            is_map = type(item) is dict
            count = len(item)
            keys = True
            minimum = 2 + max(0, count - 1)
            if is_map:
                # A code point occupies at least one UTF-8 byte. Quotes and a
                # colon remain a lower bound even for JSON-coerced keys.
                for key in item:
                    keys &= isinstance(key, str)
                    minimum += (str.__len__(key) if isinstance(key, str) else 0) + 3
            distance = 0 if count > _SHAPE_WIDTH else _SHAPE_DEPTH + 1
            children, reusable = [], True
            for child in item.values() if is_map else item:
                kind = type(child)
                if kind is str:
                    length = len(child)
                    minimum += length + 2
                    if length > PART_BYTES // 4:
                        distance = min(distance, 1)
                elif child is None:
                    minimum += 4
                elif kind is bool:
                    minimum += 4 if child else 5
                elif kind is int:
                    minimum += 1
                    if not -(2**63) <= child <= 2**64 - 1:
                        self.fast_compatible = False
                elif kind is float:
                    minimum += 1
                    if not math.isfinite(child):
                        self.fast_compatible = False
                elif kind in (dict, list, tuple):
                    children.append(child)
                else:
                    # Preserve old custom-container/scalar behavior. Their
                    # methods are not assumed to describe immutable JSON.
                    self._scan_fast(child)
                    reusable = False
            pending.append((item, (children, keys, distance, minimum, reusable)))
            pending.extend((child, None) for child in children)
        return self._features[id(value)]

    def reusable_features(self, value):
        info = self.features(value)
        return (info if info and info.reusable and not self._cyclic
                and self._part_bytes == PART_BYTES else None)


def fast_json_compatible(value):
    return JsonInspection(value).fast_compatible


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _digest(encoded):
    return hashlib.sha256(encoded).hexdigest()


def _wide(value, depth=_SHAPE_DEPTH, width=_SHAPE_WIDTH, *, _inspection=None):
    # Large member graphs can hide their record arrays below nested profile
    # headers. Partition before trial-encoding those same parents repeatedly.
    if _inspection is not None and 0 <= depth <= _SHAPE_DEPTH and width == _SHAPE_WIDTH:
        info = _inspection.reusable_features(value)
        if info is not None:
            return info.wide_distance <= depth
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
            if _wide(child, depth - 1, width, _inspection=_inspection):
                return True
    return False


def _normalized_member(value, _inspection=None):
    # Only actual non-string keys require JSON coercion. Searching encoded
    # bytes also matched ordinary string source IDs, repeatedly decoding large
    # members and every subsequent partition of the same member.
    if _inspection is not None:
        info = _inspection.reusable_features(value)
        if info is not None and info.string_keys:
            return value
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


def _save(value, budget, store, _inspection=None):
    wide = _wide(value, _inspection=_inspection)
    if not wide:
        encoded = _canonical(value)
        if len(encoded) <= budget:
            return {"reference": store(encoded), "sha256": _digest(encoded)}
    if isinstance(value, dict):
        if len(value) == 1 or (wide and len(value) <= BATCH_ITEMS):
            fields = {_key(key): _save(item, budget, store, _inspection) for key, item in value.items()}
            return _index("fields", fields, budget, store)
        items = list(value.items())
        stride = min(BATCH_ITEMS, max(1, (len(items) + 1) // 2))
        chunks = [_save(dict(items[start:start + stride]), budget, store, _inspection)
                  for start in range(0, len(items), stride)]
        return _index("map", chunks, budget, store)
    if isinstance(value, (list, tuple)):
        if len(value) == 1:
            return _index("item", _save(value[0], budget, store, _inspection), budget, store)
        stride = min(BATCH_ITEMS, max(1, (len(value) + 1) // 2))
        chunks = [_save(value[start:start + stride], budget, store, _inspection)
                  for start in range(0, len(value), stride)]
        return _index("list", chunks, budget, store)
    if isinstance(value, str) and len(value) > 1:
        middle = len(value) // 2
        return _index("text", [_save(value[:middle], budget, store, _inspection),
                               _save(value[middle:], budget, store, _inspection)], budget, store)
    raise ValueError("frozen_multi_period_member_exceeds_storage_limit")


def make_manifest(multi, *, budget, store, _inspection=None):
    # Normalize each complete member once before partitioning. Child mappings
    # already have JSON string keys, including any collisions resolved by JSON.
    inspection = _inspection or JsonInspection(multi, members=multi)
    fields = {key: _save(_normalized_member(value, inspection), budget, store, inspection)
              for key, value in multi.items()}
    return {"version": FORMAT, "fields": fields, "sha256": _digest(_canonical(fields))}


def monolithic_encoding(multi, *, budget, _inspection=None):
    """Retain the one-object path for normal reports already within the row budget."""
    if _inspection is not None:
        info = _inspection.reusable_features(multi)
        # Count every JSON edge, including repeated shared children. Only
        # string-key graphs qualify; normalization collisions cannot reduce
        # this lower bound before the legacy sorted-key encoder runs.
        if info is not None and info.string_keys and info.minimum_bytes > budget:
            return None
    if not _wide(multi, depth=1, width=16_384, _inspection=_inspection):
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
