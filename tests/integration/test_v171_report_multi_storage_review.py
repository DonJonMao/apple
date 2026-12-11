"""Large frozen reports preserve original evidence and publish atomically."""
import json
import math
import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows import report_multi_storage, report_objects
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.health_change_fixture import CUTOFF, create_health_change_fixture


def publication_counts(repo):
    return {table: repo.one(f"SELECT count(*) FROM {table}")[0] for table in
            ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")}


def publish(repo, knowledge, request_id):
    return create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"},
                         period="month", knowledge_root=knowledge, request_id=request_id)


@pytest.mark.parametrize("value,fast", [(2**100, False), (float("inf"), False),
                                       (float("nan"), False), (-0.0, True)])
def test_inspected_members_preserve_numeric_decoder_and_key_collision_semantics(value, fast):
    import hashlib

    class RecordedMapping(dict):
        pass

    multi = {"records": RecordedMapping({2: "replaced", "2": "last", None: (value, "中文")})}
    inspection = report_multi_storage.JsonInspection({"multi": multi}, members=multi)
    assert inspection.fast_compatible is fast
    expected = json.loads(json.dumps(multi, ensure_ascii=False))
    stored = {}

    def store(encoded):
        identity = hashlib.sha256(encoded).hexdigest()
        stored[identity] = encoded
        return {"$frozen_object": identity}

    manifest = report_multi_storage.make_manifest(multi, budget=1024, store=store, _inspection=inspection)
    restored = report_multi_storage.restore_members(manifest,
        fetch=lambda ref: stored[ref["$frozen_object"]], decode=json.loads)
    # JSON text compares NaN/Infinity deliberately; Python NaN != NaN.
    assert json.dumps(restored, sort_keys=True) == json.dumps(expected, sort_keys=True)
    assert restored["records"]["2"] == "last"
    if isinstance(value, int):
        assert type(restored["records"]["null"][0]) is int
        assert restored["records"]["null"][0] == value
    elif math.isnan(value):
        assert math.isnan(restored["records"]["null"][0])


def test_shared_json_edges_still_count_toward_whole_object_byte_limit(monkeypatch):
    import hashlib

    shared = {"original": "x" * 350}
    multi = {"first": [shared] * 10, "second": (shared, shared)}
    payload = {"multi": multi, "unsafe_sibling": [2**100]}
    inspection = report_multi_storage.JsonInspection(payload, members=multi)
    assert not inspection.fast_compatible
    expected = json.loads(json.dumps(multi))
    original_encoder = report_multi_storage.json.dumps

    def bounded_encoder(value, *args, **kwargs):
        # A whole-object serialization exceeds this encoder's capacity even
        # though its shared leaf fits. Part storage must preserve every edge.
        if value is multi:
            raise MemoryError("synthetic whole-object encoder capacity")
        return original_encoder(value, *args, **kwargs)

    monkeypatch.setattr(report_multi_storage.json, "dumps", bounded_encoder)
    assert report_multi_storage.monolithic_encoding(multi, budget=2048, _inspection=inspection) is None
    stored = {}

    def store(encoded):
        identity = hashlib.sha256(encoded).hexdigest()
        stored[identity] = encoded
        return {"$frozen_object": identity}

    manifest = report_multi_storage.make_manifest(multi, budget=1024, store=store, _inspection=inspection)
    assert max(map(len, stored.values())) <= 1024
    assert report_multi_storage.restore_members(manifest,
        fetch=lambda ref: stored[ref["$frozen_object"]], decode=json.loads) == expected


def test_small_inspected_graph_retains_legacy_monolithic_encoding():
    shared = {"原值": "中文、控制\n字符", "integer": 2**64 - 1}
    multi = {"first": [shared], "second": (shared,)}
    inspection = report_multi_storage.JsonInspection(multi, members=multi)
    expected = json.dumps(multi, ensure_ascii=False, sort_keys=True)
    assert report_multi_storage.monolithic_encoding(multi, budget=32768, _inspection=inspection) == expected


def test_new_save_rechecks_changed_input_and_preserves_prior_frozen_object(tmp_path, monkeypatch):
    monkeypatch.setattr(report_multi_storage, "MONOLITHIC_BYTES", 1024)
    multi = {"original": {"value": 3}}
    with closing(Repository(tmp_path / "synthetic-content.sqlite3")) as repo:
        first = report_objects._save_multi_period(repo, multi)
        multi["original"]["value"] = 2**100
        multi["original"]["extra"] = "新原文" * 1500
        second = report_objects._save_multi_period(repo, multi)
        assert first != second
        assert report_objects._read_multi_period(repo, first) == {"original": {"value": 3}}
        assert report_objects._read_multi_period(repo, second) == multi


def test_inspected_cycle_keeps_legacy_encoder_rejection():
    cycle = []
    cycle.append(cycle)
    multi = {"cycle": cycle}
    inspection = report_multi_storage.JsonInspection({"multi": multi, "unsafe": [2**100]}, members=multi)
    assert not inspection.fast_compatible
    with pytest.raises(ValueError, match="Circular reference"):
        report_multi_storage.monolithic_encoding(multi, budget=1024, _inspection=inspection)


@pytest.mark.parametrize("source", [
    {"动作": [3, "有引号\"10\":、转义和中文"], "排序": {"c": "二", "a": "一"}},
    {"来源版本": {2: {2: "次要", 10: "主要"}, 10: "其他"}},
    {"来源版本": {2: "早", "2": "晚", None: "空", "真实": [True], 1.5e-07: "极小"}},
    {"布尔": {True: "是", False: "否"}, "非有限": {float("inf"): "上", float("-inf"): "下"}},
    {"来源版本": {"2": "晚", "10": "早", "false": "原字符串", "null": "原字符串", "NaN": "原字符串"}},
])
def test_partition_members_match_previous_canonical_audit_bytes(source):
    expected = json.dumps(json.loads(json.dumps(source, ensure_ascii=False)),
                          ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    stored = {}

    def save(data):
        stored["member"] = data
        return {"$frozen_object": "member"}

    manifest = report_multi_storage.make_manifest({"items": source}, budget=32768, store=save)
    assert stored["member"] == expected
    assert report_multi_storage.restore_audit_members(manifest, {"member": json.loads(expected)}) == {
        "items": json.loads(expected)}


def test_partition_normalizes_mixed_keys_once_before_small_row_splits():
    source = {"来源": {2: {2: "原组" * 200, 10: "其他"}, "2": {None: "最后版本" * 100}},
              "记录": [{"10": index, "2": "实际值" * 400} for index in range(20)]}
    expected = json.loads(json.dumps(source, ensure_ascii=False))
    saved = {}

    def store(encoded):
        import hashlib

        identity = hashlib.sha256(encoded).hexdigest()
        saved[identity] = encoded
        return {"$frozen_object": identity}

    manifest = report_multi_storage.make_manifest({"member": source}, budget=1024, store=store)
    assert max(map(len, saved.values())) <= 1024
    restored = report_multi_storage.restore_members(manifest,
        fetch=lambda ref: saved[ref["$frozen_object"]], decode=json.loads)
    assert restored == {"member": expected}
    assert report_multi_storage.restore_audit_members(manifest, {key: json.loads(value) for key, value in saved.items()}) == restored


def test_impossible_reference_index_budget_fails_without_recursive_wrapping():
    def store(encoded):
        import hashlib

        return {"$frozen_object": hashlib.sha256(encoded).hexdigest()}

    with pytest.raises(ValueError, match="frozen_multi_period_index_exceeds_storage_limit"):
        report_multi_storage.make_manifest({"text": "原文" * 1000}, budget=256, store=store)


def test_month_members_survive_sqlite_row_limit_and_preserve_auditable_originals(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-month.sqlite3"
    create_health_change_fixture(path)
    whole_multi = {}
    original_writer = report_objects._save_multi_period
    row_limit = 16 * 1024

    def write_under_limit(repo, multi, **options):
        whole_multi.update(json.loads(json.dumps(multi)))
        limit = sqlite3.SQLITE_LIMIT_LENGTH
        previous = repo.conn.setlimit(limit, row_limit)
        try:
            # The old monolithic row really fails at the individual-row limit.
            with pytest.raises(sqlite3.DataError, match="string or blob too big"):
                report_objects.save_object(repo, "report-multi-period", multi)
            return original_writer(repo, multi, **options)
        finally:
            repo.conn.setlimit(limit, previous)

    monkeypatch.setattr(report_objects, "_save_multi_period", write_under_limit)
    with closing(Repository(path)) as repo:
        report = publish(repo, tmp_path / "knowledge", "bounded-month")
        report_id = report["report_id"]
        manifest = report_objects.read_object(repo, report["multi_period_details_ref"])
        assert manifest["version"] == report_multi_storage.FORMAT
        assert set(manifest["fields"]) == set(whole_multi)
        stored = repo.rows("SELECT object_id,length(CAST(payload_json AS BLOB)) AS size FROM report_content_object "
                           "WHERE kind=?", (report_multi_storage.PART_KIND,))
        assert len(stored) > len(whole_multi) and max(row["size"] for row in stored) < row_limit
        assert report_objects.read_multi_period(repo, report) == whole_multi
        assert load_report(repo, report_id, include_details=True)["multi_period"] == whole_multi

        before = publication_counts(repo)
        downloaded = repo.one("SELECT markdown FROM joint_period_report WHERE report_id=?", (report_id,))[0].encode()
        for kind in ("strength", "body"):
            entries = trajectory_page(repo, report_id, kind=kind)
            assert entries["total"] > 0
            detail = trajectory_detail(repo, report_id, entries["items"][0]["series_id"])
            assert any(item["row"] for item in detail["items"])
        restored = report_objects.reconstruct_report(json.loads(json.dumps(
            report_objects.audit_bundle(repo, report_id), ensure_ascii=False, sort_keys=True)))
        assert restored == load_report(repo, report_id, include_details=True)
        assert load_report(repo, report_id)["markdown"].encode() == downloaded
        assert publication_counts(repo) == before

        # A selected small member reads only its part. Other stored content is
        # neither consulted nor required for unrelated preview/download paths.
        raw_read = report_objects._read_object_json
        selected = []

        def counted(repo, reference, user_id):
            selected.append(reference)
            return raw_read(repo, reference, user_id)

        monkeypatch.setattr(report_objects, "_read_object_json", counted)
        window_reference = manifest["fields"]["window"]["reference"]
        assert report_objects.read_multi_period(repo, report, fields=("window",)) == {"window": whole_multi["window"]}
        assert selected == [report["multi_period_details_ref"], window_reference]
        window_id = window_reference["$frozen_object"]
        bundle = report_objects.audit_bundle(repo, report_id)
        bundle["content_objects"][window_id] = {"window": "changed"}
        with pytest.raises(ValueError, match="frozen_multi_period_member_digest_mismatch"):
            report_objects.reconstruct_report(bundle)
        repo.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE object_id=?", (window_id,))
        with pytest.raises(ValueError, match="frozen_multi_period_member_digest_mismatch"):
            report_objects.read_multi_period(repo, report, fields=("window",))
        repo.conn.rollback()
        assert load_report(repo, report_id)["markdown"].encode() == downloaded


def test_mid_member_insert_failure_rolls_back_report_and_retries_once(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-atomic.sqlite3"
    create_health_change_fixture(path)
    monkeypatch.setattr(report_multi_storage, "MONOLITHIC_BYTES", 1024)
    with closing(Repository(path)) as repo:
        before = publication_counts(repo)
        assert all(count == 0 for count in before.values())
        repo.conn.execute("""CREATE TEMP TRIGGER stop_multi_insert BEFORE INSERT ON report_content_object
            WHEN NEW.kind='report-multi-period-part' AND
                (SELECT count(*) FROM report_content_object WHERE kind=NEW.kind)>=3
            BEGIN SELECT RAISE(ABORT, 'synthetic mid-member insert failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic mid-member insert failure"):
            publish(repo, tmp_path / "knowledge", "retryable-month")
        assert publication_counts(repo) == before
        repo.conn.execute("DROP TRIGGER stop_multi_insert")
        issued = publish(repo, tmp_path / "knowledge", "retryable-month")
        after = publication_counts(repo)
        assert after["joint_period_report"] == after["analysis_run"] == 1
        assert after["report_content_object"] > 3
        assert publish(repo, tmp_path / "knowledge", "retryable-month") == issued
        assert publication_counts(repo) == after
