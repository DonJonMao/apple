"""Bounded immutable storage for the members of a frozen multi-period report."""
from __future__ import annotations

import hashlib
import json

FORMAT = "report-multi-period-members-1"
PART_KIND = "report-multi-period-part"
PART_BYTES = 8 * 1024 * 1024
MONOLITHIC_BYTES = 32 * 1024 * 1024
BATCH_ITEMS = 1024


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _digest(encoded):
    return hashlib.sha256(encoded).hexdigest()


def _wide(value, depth=4, width=BATCH_ITEMS // 4):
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


def _save(value, budget, store):
    wide = _wide(value)
    if not wide:
        encoded = _canonical(value)
        if len(encoded) <= budget:
            return {"reference": store(encoded), "sha256": _digest(encoded)}
    if isinstance(value, dict):
        if len(value) == 1 or (wide and len(value) <= BATCH_ITEMS):
            fields = {_key(key): _save(item, budget, store) for key, item in value.items()}
            return _index("fields", fields, budget, store)
        items = list(value.items())
        stride = min(BATCH_ITEMS, max(1, (len(items) + 1) // 2))
        chunks = [_save(dict(items[start:start + stride]), budget, store) for start in range(0, len(items), stride)]
        return _index("map", chunks, budget, store)
    if isinstance(value, (list, tuple)):
        if len(value) == 1:
            return _index("item", _save(value[0], budget, store), budget, store)
        stride = min(BATCH_ITEMS, max(1, (len(value) + 1) // 2))
        chunks = [_save(value[start:start + stride], budget, store) for start in range(0, len(value), stride)]
        return _index("list", chunks, budget, store)
    if isinstance(value, str) and len(value) > 1:
        middle = len(value) // 2
        return _index("text", [_save(value[:middle], budget, store), _save(value[middle:], budget, store)], budget, store)
    raise ValueError("frozen_multi_period_member_exceeds_storage_limit")


def make_manifest(multi, *, budget, store):
    # Normalize each complete member once before partitioning. Child mappings
    # already have JSON string keys, including any collisions resolved by JSON.
    fields = {key: _save(_normalized_member(value), budget, store) for key, value in multi.items()}
    return {"version": FORMAT, "fields": fields, "sha256": _digest(_canonical(fields))}


def monolithic_encoding(multi, *, budget):
    """Retain the one-object path for normal reports already within the row budget."""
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
