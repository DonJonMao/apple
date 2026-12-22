"""S7. Run python -B -m tests.core_rewrite.alias_trial ROOT17 on archived sources."""
import json
import os
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from healthzip.db import apple_history, repository, workspace
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers import apple_xml
from tests.core_rewrite.compare_programs import CANDIDATE, run_isolated

CUTOFF = "2099-01-01T00:00:00Z"


def _weigh(db, kg, hour, sync=True):
    xml = Element("HealthData")
    SubElement(xml, "ExportDate", value=str(kg))
    when = f"2025-11-12 {hour}:00:00 +0800"
    row = SubElement(xml, "Record", type="HKQuantityTypeIdentifierBodyMass", sourceName="Home",
                     device="scale", unit="kg", value=str(kg), uuid="fa9fe6ed-656e-41aa-a63b-afa874f1aa48",
                     startDate=when, endDate=when)
    if sync:
        SubElement(row, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="sync")
    archive = db.path.with_name(f"{kg}-{hour}-{sync}.zip")
    with ZipFile(archive, "w") as output:
        output.writestr("apple_health_export/export.xml", tostring(xml))
    assert apple_xml.import_apple_zip(archive, db).status == "completed"


def _seed(path):
    assert repository.REPOSITORY_MIGRATION_REVISION == 17
    workspace.activate(path, create=True)
    with closing(repository.Repository(path)) as db:
        _weigh(db, 82, 18)
        _weigh(db, 80, 18)
        review, = apple_history.pending_weights(db)
        chosen, = [row["fingerprint"] for row in review["variants"] if row["kg"] == 80]
        apple_history.resolve_weight(db, review["token"], chosen)
        # Revision 17 treated the same UUID without a sync key as a separate observation.
        _weigh(db, 82, 18, sync=False)
        _weigh(db, 77, 12)
        _weigh(db, 78, 12)
        review, = apple_history.pending_weights(db)
        apple_history.resolve_weight(db, review["token"], "independent")
        assert not apple_history.pending_weights(db)


def _verify(path):
    from tests.core_rewrite.rollback_trial import _equal, _snapshot

    assert repository.REPOSITORY_MIGRATION_REVISION == 18
    before, old = _snapshot(path), workspace.active()
    assert workspace.inspect(path)["revision"] == 17
    assert before["health_sample"].total() == 5 and before["apple_weight_decision"].total() == 2
    assert before["source_revision"].total() == before["source_publication"].total() == 11
    assert before["fact_publication"].total() == old["watermark"][0] == 7
    with closing(repository.Repository(path, read_only=True)) as ro:
        assert sorted(r["raw_value"] for r in samples_as_of(ro, CUTOFF)) == ["77", "78", "80", "82"]
        original = [dict(r) for r in ro.rows("SELECT * FROM health_sample ORDER BY id")]
        assert [r["raw_value"] for r in original] == ["82", "80", "82", "77", "78"]
        assert [r["record_status"] for r in original] == ["superseded", "active", "active", "active", "active"]
    _equal(before, _snapshot(path))
    saved = None
    for _ in range(2):
        with closing(repository.Repository(path)) as db:
            assert db.activation_id == old["activation_id"] and db.workspace_uuid == old["workspace_uuid"]
            assert sorted(r["raw_value"] for r in samples_as_of(db, CUTOFF)) == ["77", "78"]
            review, = apple_history.pending_weights(db)
            assert sorted(v["kg"] for v in review["variants"]) == [80, 82]
            rows = [dict(r) for r in db.rows("SELECT * FROM health_sample ORDER BY id")]
            assert rows == [dict(row, record_status="pending_review") if index in (1, 2) else row
                            for index, row in enumerate(original)]
            assert [r[0] for r in db.rows("SELECT sequence FROM fact_publication ORDER BY sequence")] == list(range(1, 9))
            revisions = db.rows("""SELECT revision_id,record_id,sequence,json_extract(payload_json,'$.record_status')
                                   FROM source_revision JOIN source_publication USING(revision_id)
                                   WHERE revision_id>11 ORDER BY revision_id""")
            assert [tuple(r) for r in revisions] == [(12, 2, 8, "pending_review"), (13, 3, 8, "pending_review")]
        after, active = _snapshot(path), workspace.active()
        assert before["apple_weight_decision"] == after["apple_weight_decision"]
        for table, count in (("source_revision", 13), ("source_publication", 13), ("fact_publication", 8)):
            assert before[table] < after[table] and after[table].total() == count
        assert active["watermark"] == workspace.inspect(path)["watermark"] and active["watermark"][0] == 8
        assert active == {**old, "watermark": active["watermark"]}
        assert workspace.inspect(path)["revision"] == 18
        if saved is not None:
            _equal(saved, after)
        else:
            saved = after
    copy, = workspace.selector().parent.glob("upgrade-*.sqlite3")
    _equal(before, _snapshot(copy))
    print(json.dumps(dict(before=old["watermark"], after=active["watermark"],
                          changed={k: [before[k].total(), after[k].total()] for k in before if before[k] != after[k]},
                          unchanged_decisions=after["apple_weight_decision"].total())))


if __name__ == "__main__":
    root, = sys.argv[1:]
    if root in ("--seed", "--verify"):
        for module in (workspace, repository, apple_history, apple_xml):
            assert Path(module.__file__).resolve().is_relative_to(os.environ["HEALTHZIP_CHECKOUT"])
        assert workspace.selector().is_relative_to(Path.cwd()) and Path.cwd() == Path.home()
        (_seed if root == "--seed" else _verify)(Path.cwd() / "managed.db")
    else:
        with TemporaryDirectory() as home:
            run_isolated(root, home, __file__, "--seed")
            run_isolated(CANDIDATE, home, __file__, "--verify")
