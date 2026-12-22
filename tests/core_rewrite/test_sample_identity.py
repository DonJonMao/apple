"""Physical evidence, measurement identity and visibility are independent."""
import json
from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import current_source_rows, samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.incremental import import_json_payload

UID = "8f864b07-f25d-41ab-bd1a-cc628a96aeba"
OTHER = "7065b513-a18c-4df2-bc8e-4b6bfa684143"
HRV = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"
SYNC = "HKMetadataKeySyncIdentifier"
VERSION = "HKMetadataKeySyncVersion"
STEPS = "HKQuantityTypeIdentifierStepCount"
WINDOW = dict(window_start="2024-03-05T00:00:00+08:00", window_end="2024-03-06T00:00:00+08:00",
              canonical_types=["steps"])
CUTOFF = "2030-01-01T00:00:00Z"


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "measurements.db")) as db:
        yield db


def observation(value, uid=UID, hour=8, minutes=1, **overrides):
    return dict(dict(uuid=uid, type=HRV, sourceName="Watch", sourceVersion="1", device="watch-A",
                     unit="ms", value=str(value), startDate=f"2024-03-05T{hour:02}:00:00+08:00",
                     endDate=f"2024-03-05T{hour:02}:{minutes:02}:00+08:00"), **overrides)


def archive(repo, *observations, entries=()):
    xml = Element("HealthData")
    for item in observations:
        record = SubElement(xml, "Record", {k: v for k, v in item.items() if v is not None})
        for key, value in entries:
            SubElement(record, "MetadataEntry", key=key, value=value)
    path = repo.path.with_suffix(".zip")
    with ZipFile(path, "w") as output:
        output.writestr("export.xml", tostring(xml))
    return import_apple_zip(path, repo)


def select(repo, *, excluded=None, include_pending=False):
    from healthzip.db.sample_identity import select_samples

    with closing(Repository(repo.path, read_only=True)) as read:
        rows = [dict(r) for r in read.rows("""SELECT h.*,max(s.revision_id) AS source_revision_id
            FROM health_sample h JOIN source_revision s ON h.id=s.record_id
            AND s.table_name='health_sample' GROUP BY h.id ORDER BY h.id""")]
        return select_samples(read.conn, rows, excluded=excluded, include_pending=include_pending)


@pytest.mark.parametrize("route", ["zip", "json"])
def test_hrv_keeps_the_two_original_identities_and_every_receipt(repo, route):
    first, second = observation(30), observation(60, uid=OTHER, hour=9)
    entries = [(SYNC, "x"), (VERSION, "1"), ("note", "a"), ("note", "b")] if route == "zip" else []
    before = archive(repo, first, entries=entries)
    archive(repo, second)
    if route == "zip":
        repeat = archive(repo, first, entries=reversed(entries))
        originals = [json.loads(r[0])["MetadataEntry"] for r in repo.rows(
            "SELECT metadata_json FROM health_sample WHERE source_record_id=? ORDER BY id", (UID,))]
        assert originals[1] == originals[0][::-1]
    else:
        repeat = import_json_payload({"samples": [first]}, repo, source_name="mobile:primary")
    excluded = []
    rows = select(repo, excluded=excluded)
    assert [(r["id"], r["raw_value"]) for r in rows] == [(1, "30"), (2, "60")]
    assert not excluded
    evidence = rows[0]["sample_evidence"]
    assert [(p["id"], p["import_batch_id"]) for p in evidence] == [(1, before.batch_id), (3, repeat.batch_id)]
    assert all(p["source_revision_id"] for p in evidence)
    assert repo.count("health_sample") == 3


def steps(value, **overrides):
    return observation(value, **dict(dict(type=STEPS, unit="count", minutes=0), **overrides))


def values(rows):
    return [(r["id"], int(r["raw_value"])) for r in rows]


@pytest.mark.parametrize("interval", [True, False])
def test_step_mirrors_retain_the_original_point_or_two_intervals(repo, interval):
    if interval:
        first = steps(1000, minutes=10)
        archive(repo, first, steps(500, uid=OTHER, hour=9, minutes=10))
        import_json_payload({"samples": [first]}, repo, source_name="phone")
        expected = [(1, 1000), (2, 500)]
    else:
        entries = [(SYNC, "steps-x"), (VERSION, "1")]
        archive(repo, steps(100), entries=entries)
        archive(repo, steps(100), entries=reversed(entries))
        expected = [(1, 100)]
    with closing(Repository(repo.path, read_only=True)) as db:
        selected = samples_as_of(db, CUTOFF, **WINDOW)
        assert values(selected) == values(current_source_rows(db, "health_sample", **WINDOW)) == expected
        assert [e["id"] for e in selected[0]["sample_evidence"]] == [1, len(expected) + 1]


@pytest.mark.parametrize("move", [True, False])
def test_point_correction_and_delete_follow_only_the_proved_lineage(repo, move):
    first = steps(100, device=None, sourceVersion=None)
    archive(repo, first, entries=[(SYNC, "steps-x"), (VERSION, "1")])
    archive(repo, dict(first, sourceName="Independent"), dict(first, device="watch-B"))
    second = dict(first, value=110, sync_version=2)
    if move:
        second.update(startDate="2024-03-08T00:00:00Z", endDate="2024-03-08T00:00:00Z")
    cutoffs = []
    for payload in ({"samples": [dict(first, sync_version=1)]}, {"samples": [second]},
                    {"deleted": [{"id": UID, "sync_version": 3}]}):
        result = import_json_payload(payload, repo, source_name="mobile:primary")
        assert result.status == "completed"
        cutoffs.append(repo.one("SELECT max(published_at) FROM fact_publication")[0])
    independent = [(2, 100), (3, 100)]
    with closing(Repository(repo.path, read_only=True)) as db:
        before, corrected, deleted = [samples_as_of(db, cutoff, **WINDOW) for cutoff in cutoffs]
        assert values(before) == [(1, 100), *independent]
        assert [e["id"] for e in before[0]["sample_evidence"]] == [1, 4]
        assert values(corrected) == (independent if move else [*independent, (5, 110)])
        full = samples_as_of(db, cutoffs[1])
        assert values(full) == [*independent, (5, 110)]
        assert {e["id"] for e in full[-1]["sample_evidence"]} == {1, 4, 5}
        assert values(deleted) == values(current_source_rows(db, "health_sample")) == independent
        assert values(samples_as_of(db, cutoffs[2], include_deleted=True)) == [
            (1, 100), *independent, (4, 100), (5, 110)]


@pytest.mark.parametrize("sync", [{"sync_version": 1}, {}], ids=["same_version", "unknown_version"])
def test_conflict_only_quarantines_disputed_measurements(repo, sync):
    archive(repo, steps(100), entries=[(SYNC, "steps-x"), (VERSION, "1")])
    archive(repo, steps(500, uid=OTHER, hour=9))
    import_json_payload({"samples": [steps(101, **sync)]}, repo, source_name="phone")
    excluded = []
    assert values(samples_as_of(repo, CUTOFF, excluded=excluded)) == [(2, 500)]
    assert {(e["id"], e["reason"]) for e in excluded} == {
        (1, "sample_identity_conflict"), (3, "sample_identity_conflict")}
    with_pending = samples_as_of(repo, CUTOFF, include_pending=True)
    assert [r["id"] for r in with_pending if r.get("count_exclusion_reason")] == [1, 3]
    assert [r["id"] for r in with_pending if r["record_status"] == "active"] == [2]


def test_time_and_value_are_insufficient_without_an_identifier(repo):
    row = steps(100, uid=None)
    archive(repo, row)
    import_json_payload({"samples": [row]}, repo, source_name="phone")
    assert values(samples_as_of(repo, CUTOFF)) == [(1, 100), (2, 100)]


def test_ambiguous_printable_label_cannot_link_two_upstream_owners(repo):
    row = steps(100)
    archive(repo, row)
    import_json_payload({"samples": [row]}, repo, source_name="mobile:primary")
    import_json_payload({"samples": [dict(row, uuid="primary:" + UID)]}, repo, source_name="mobile")
    assert repo.one("SELECT count(DISTINCT source_record_id) FROM health_sample WHERE id>1")[0] == 1
    assert values(samples_as_of(repo, CUTOFF)) == [(1, 100), (3, 100)]
    import_json_payload({"deleted": [{"id": UID}]}, repo, source_name="mobile:primary")
    assert values(samples_as_of(repo, CUTOFF)) == [(3, 100)]


def test_two_receipted_owners_make_only_the_shared_archive_ambiguous(repo):
    row = steps(100)
    archive(repo, row)
    for name in ("phone", "other"):
        import_json_payload({"samples": [row]}, repo, source_name=name)
    excluded = []
    assert values(samples_as_of(repo, CUTOFF, excluded=excluded)) == [(2, 100), (3, 100)]
    assert [(e["id"], e["reason"]) for e in excluded] == [(1, "ambiguous_sample_owner")]


@pytest.mark.parametrize("key", [SYNC, VERSION])
@pytest.mark.parametrize("route", ["zip", "json"])
def test_contradictory_metadata_cannot_vote_or_hide_an_independent_row(repo, key, route):
    source = [(SYNC, "steps-x"), (VERSION, "1")]
    archive(repo, steps(100), entries=source)
    contradictory = [*source, (key, "2")]
    if route == "zip":
        archive(repo, steps(100), entries=contradictory)
    else:
        sample = steps(100, MetadataEntry=[dict(key=k, value=v) for k, v in contradictory])
        import_json_payload({"samples": [sample]}, repo, source_name="phone")
    archive(repo, steps(500, uid=OTHER))
    excluded = []
    assert values(samples_as_of(repo, CUTOFF, excluded=excluded)) == [(1, 100), (3, 500)]
    assert [(e["id"], e["reason"]) for e in excluded] == [(2, "ambiguous_sample_identifier")]
    assert len(json.loads(repo.one("SELECT metadata_json FROM health_sample WHERE id=2")[0])["MetadataEntry"]) == 3


def test_sync_only_identifier_allows_a_single_consistent_pair(repo):
    entries = [(SYNC, "steps-x"), (VERSION, "1")]
    archive(repo, steps(100, uid=None), entries=entries)
    archive(repo, steps(100), entries=reversed(entries))
    assert values(samples_as_of(repo, CUTOFF, **WINDOW)) == [(1, 100)]
    archive(repo, steps(100, uid=OTHER), entries=entries)
    excluded = []
    assert values(samples_as_of(repo, CUTOFF, excluded=excluded, **WINDOW)) == [(2, 100), (3, 100)]
    assert [(e["id"], e["reason"]) for e in excluded] == [(1, "ambiguous_sample_identifier")]


@pytest.mark.parametrize("upstream", [UID, OTHER])
def test_historical_raw_upstream_must_match_the_exact_receipt(repo, upstream):
    row = steps(100)
    archive(repo, row)
    result = import_json_payload({"samples": [row]}, repo, source_name="legacy:phone")
    # Model the old raw upstream spelling without a structured entity key.
    repo.conn.execute("UPDATE ingest_event SET entity_key=NULL,upstream_id=? WHERE batch_id=?",
                      (upstream, result.batch_id))
    repo.conn.commit()
    excluded = []
    selected = samples_as_of(repo, CUTOFF, excluded=excluded)
    assert values(selected) == [(1, 100)]
    if upstream == UID:
        assert [e["id"] for e in selected[0]["sample_evidence"]] == [1, 2]
        assert not excluded
    else:
        assert "sample_evidence" not in selected[0]
        assert [(e["id"], e["reason"]) for e in excluded] == [(2, "ambiguous_sample_owner")]


@pytest.mark.parametrize("independent", [True, False])
def test_published_weight_decision_prevails_over_a_json_copy(repo, independent):
    first = observation(80, type="HKQuantityTypeIdentifierBodyMass", unit="kg")
    archive(repo, first)
    archive(repo, dict(first, value="82"))
    import_json_payload({"samples": [first]}, repo, source_name="phone")
    before = repo.one("SELECT max(published_at) FROM fact_publication")[0]
    group, = pending_weights(repo)
    accepted, = [v["fingerprint"] for v in group["variants"] if v["kg"] == 82]
    resolve_weight(repo, group["token"], "independent" if independent else accepted)
    with closing(Repository(repo.path, read_only=True)) as read:
        assert not samples_as_of(read, before)
        expected = [(1, 80), (2, 82)] if independent else [(2, 82)]
        assert values(samples_as_of(read, CUTOFF)) == expected
        assert values(current_source_rows(read, "health_sample")) == expected
