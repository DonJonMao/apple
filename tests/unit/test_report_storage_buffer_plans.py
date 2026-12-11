"""Byte-bounded report plans avoid retrying large parents or splitting fit data."""
import hashlib
import json
from collections import Counter

from healthzip.workflows import report_multi_storage as storage


def save_members(multi, budget, inspection=None):
    saved, writes = {}, []

    def store(encoded):
        assert len(encoded) <= budget
        identity = hashlib.sha256(encoded).hexdigest()
        saved[identity] = encoded
        writes.append(encoded)
        return {"$frozen_object": identity}

    manifest = storage.make_manifest(multi, budget=budget, store=store, _inspection=inspection)
    def fetch(reference):
        return saved[reference["$frozen_object"]]

    assert storage.restore_members(manifest, fetch=fetch, decode=json.loads) == json.loads(json.dumps(multi))
    assert storage.restore_audit_members(manifest, {key: json.loads(value) for key, value in saved.items()}) == json.loads(json.dumps(multi))
    return manifest, saved, writes


def test_known_oversized_wide_parents_are_not_encoded_again_and_items_are_encoded_once(monkeypatch):
    groups = [{"source_ids": [index] * 308, "original": str(index) * 100} for index in range(6)]
    value = {"groups": groups, "exclusions": [0] * 300}
    metric = {"value": value, "title": "原始记录"}
    multi = {"metric": metric}
    inspection = storage.JsonInspection(multi, members=multi)
    inspection.encoded_members(multi)
    original, counts = storage._canonical, Counter()
    group_ids = {id(group) for group in groups}

    def checked(item):
        assert item is not metric and item is not value and item is not groups
        if id(item) in group_ids:
            counts[id(item)] += 1
        return original(item)

    monkeypatch.setattr(storage, "_canonical", checked)
    _, saved, _ = save_members(multi, 4096, inspection)
    assert counts == Counter({id(group): 1 for group in groups})
    blocks = [json.loads(encoded) for encoded in saved.values() if encoded.startswith(b"[{\"")]
    assert [item for block in blocks for item in block] == groups


def test_nested_wide_mapping_that_fits_is_one_part_without_temporary_child_writes():
    wide = {f"source-{index}": f"unique-revision-{index}" for index in range(1200)}
    groups = [{"source_ids": [index] * 308, "original": str(index) * 30000} for index in range(5)]
    multi = {"metric": {"groups": groups, "wide": wide}}
    encoded_wide = storage._canonical(wide)
    assert len(encoded_wide) < 65536 < len(storage._canonical(multi["metric"]))
    _, _, writes = save_members(multi, 65536)
    assert writes.count(encoded_wide) == 1
    assert not set(map(storage._canonical, wide.values())).intersection(writes)


def test_five_megabyte_array_items_remain_whole_and_are_not_retried(monkeypatch):
    groups = [{"source_ids": [index] * 308, "original": str(index) * 5_100_000} for index in range(2)]
    multi = {"metric": {"value": {"groups": groups}}}
    inspection = storage.JsonInspection(multi, members=multi)
    inspection.encoded_members(multi)
    original, counts = storage._canonical, Counter()
    expected_blocks = [b"[" + original(group) + b"]" for group in groups]
    group_ids = {id(group) for group in groups}

    def checked(item):
        if id(item) in group_ids:
            counts[id(item)] += 1
        return original(item)

    monkeypatch.setattr(storage, "_canonical", checked)
    _, _, writes = save_members(multi, storage.PART_BYTES, inspection)
    assert counts == Counter({id(group): 1 for group in groups})
    assert all(writes.count(block) == 1 for block in expected_blocks)


def test_oversized_array_item_preserves_list_wrapper_order_and_audit():
    multi = {"records": ["原始值" * 900, {"order": 2}, [3, 4], "last"]}
    manifest, saved, _ = save_members(multi, 1024)
    root = json.loads(saved[manifest["fields"]["records"]["index"]["$frozen_object"]])
    assert "list" in root
    first = json.loads(saved[root["list"][0]["index"]["$frozen_object"]])
    assert "item" in first


def test_small_but_wide_monolithic_report_keeps_legacy_bytes_after_member_preparation(monkeypatch):
    records = {f"source-{index}": f"原始修订-{index}" for index in range(1200)}
    multi = {"records": records, "message": "宽图仍完整保存"}
    expected = json.dumps(multi, ensure_ascii=False, sort_keys=True)
    assert len(expected.encode()) < storage.MONOLITHIC_BYTES
    counts = Counter()
    original = storage.json.dumps

    def counted(item, *args, **kwargs):
        if item is records:
            counts["member"] += 1
        if item is multi:
            counts["legacy"] += 1
        return original(item, *args, **kwargs)

    monkeypatch.setattr(storage.json, "dumps", counted)
    inspection = storage.JsonInspection(multi, members=multi)
    assert storage.monolithic_encoding(multi, budget=storage.MONOLITHIC_BYTES, _inspection=inspection) == expected
    # Shape selects encoding order. A wide-but-small graph may pay for both
    # preparation and its exact legacy encoding; this is not a one-pass claim.
    assert counts == {"member": 1, "legacy": 1}
